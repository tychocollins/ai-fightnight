"""Run one bout and produce its JSON log (schema afl.bout/1)."""
from __future__ import annotations

import concurrent.futures as cf
import copy
import datetime as dt
import json
import random
import uuid
from pathlib import Path

from .rules import BLOCK, HOLD, MID, RULES, SPECIAL, resolve, step_range

SIDES = ("A", "B")


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def _other(s):
    return "B" if s == "A" else "A"


class BudgetExceeded(RuntimeError):
    pass


def _strip_meta(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _friendly_name(fighter) -> str:
    raw = getattr(fighter, "name", "") or getattr(fighter, "model", "") or "Fighter"
    if "/" not in raw:
        return raw
    slug = raw.split("/", 1)[-1].split(":", 1)[0]
    parts = slug.split("-")
    out, i = [], 0
    brands = {
        "gpt": "GPT", "deepseek": "DeepSeek", "claude": "Claude",
        "gemini": "Gemini", "grok": "Grok", "qwen4": "Qwen 4",
        "kimi": "Kimi", "mistral": "Mistral", "v4": "V4", "v4.1": "V4.1",
    }
    while i < len(parts):
        p, low = parts[i], parts[i].lower()
        if low == "gpt" and i + 1 < len(parts) and parts[i + 1][:1].isdigit():
            out.append(f"GPT-{parts[i + 1]}")
            i += 2
            continue
        if low in brands:
            out.append(brands[low])
        elif p[:1].isdigit():
            out.append(p)
        else:
            out.append(p.capitalize())
        i += 1
    return " ".join(out) or raw


def run_bout(fighter_a, fighter_b, *, rules: dict = RULES, seed: int | None = None,
             max_cost: float = 2.0, parallel: bool = True, card: dict | None = None,
             identities: dict | None = None, on_event=None) -> dict:
    """Run a full bout. Both fighters receive symmetric opponent identity
    (name, optional nickname and record) while moves and footwork remain
    simultaneous and blind. Returns the log dict."""
    seed = seed if seed is not None else random.randrange(2**31)
    random.seed(seed)
    F = {"A": fighter_a, "B": fighter_b}
    ident = {}
    for s in SIDES:
        info = (identities or {}).get(s) or {}
        ident[s] = {
            "name": info.get("name") or _friendly_name(F[s]),
            "nickname": info.get("nickname") or getattr(F[s], "nickname", None),
            "record": info.get("record") or getattr(F[s], "record", None),
        }
    hp = {s: rules["start_hp"] for s in SIDES}
    specials = {s: rules["special_uses"] for s in SIDES}
    plan = {s: "" for s in SIDES}
    hist = {s: [] for s in SIDES}  # per-fighter view of history
    cost = {s: 0.0 for s in SIDES}
    tokens = {s: {"prompt": 0, "completion": 0} for s in SIDES}
    errors = {s: 0 for s in SIDES}
    cur_range = rules.get("start_range", MID)
    retreats = {s: 0 for s in SIDES}
    on_ropes = {s: False for s in SIDES}

    log = {
        "schema": "afl.bout/1",
        "bout_id": uuid.uuid4().hex[:12],
        "created_at": _now(),
        "seed": seed,
        "card": card or {},
        "rules": copy.deepcopy(rules),
        "fighters": {s: {"name": F[s].name, "model": F[s].model} for s in SIDES},
        "exchanges": [],
        "corners": [],
    }

    pool = cf.ThreadPoolExecutor(max_workers=2) if parallel else None

    def both(fn_a, fn_b):
        if pool:
            fa, fb = pool.submit(fn_a), pool.submit(fn_b)
            return {"A": fa.result(), "B": fb.result()}
        return {"A": fn_a(), "B": fn_b()}

    def account(side, out):
        m = out.get("_meta") or {}
        cost[side] += m.get("cost", 0.0)
        tokens[side]["prompt"] += m.get("prompt_tokens", 0)
        tokens[side]["completion"] += m.get("completion_tokens", 0)
        errors[side] += len(m.get("errors", [])) + (1 if out.get("_fallback") else 0)
        if sum(cost.values()) > max_cost:
            raise BudgetExceeded(f"bout cost passed ${max_cost:.2f}")

    def view(side, rnd, ex, **extra):
        o = _other(side)
        v = {"round": rnd, "rounds": rules["rounds"], "exchange": ex,
             "exchanges_per_round": rules["exchanges_per_round"],
             "my_name": ident[side]["name"],
             "my_nickname": ident[side]["nickname"],
             "my_record": ident[side]["record"],
             "opp_name": ident[o]["name"],
             "opp_nickname": ident[o]["nickname"],
             "opp_record": ident[o]["record"],
             "range": cur_range,
             "my_on_ropes": on_ropes[side],
             "opp_on_ropes": on_ropes[o],
             "my_hp": hp[side], "opp_hp": hp[o],
             "my_specials": specials[side], "opp_specials": specials[o],
             "my_plan": plan[side], "history": hist[side]}
        v.update(extra)
        return v

    result = None
    n = 0
    try:
        for rnd in range(1, rules["rounds"] + 1):
            cur_range = rules.get("start_range", MID)
            retreats = {s: 0 for s in SIDES}
            on_ropes = {s: False for s in SIDES}
            for ex in range(1, rules["exchanges_per_round"] + 1):
                n += 1
                t0 = _now()
                # 1. TAUNT (simultaneous: neither sees the other's taunt first)
                taunts = both(lambda: F["A"].taunt(view("A", rnd, ex)),
                              lambda: F["B"].taunt(view("B", rnd, ex)))
                for s in SIDES:
                    account(s, taunts[s])
                t_taunt = _now()
                # 2. LOCK IN (each sees the other's public taunt)
                def lock(s):
                    o = _other(s)
                    return F[s].lock_in(
                        view(s, rnd, ex,
                             my_taunt=taunts[s]["taunt"],
                             my_intent=(taunts[s]["private_notes"] or {}).get("intent", ""),
                             opp_claim=taunts[o]["claimed_move"]),
                        taunts[o]["taunt"])
                picks = both(lambda: lock("A"), lambda: lock("B"))
                for s in SIDES:
                    account(s, picks[s])
                t_lock = _now()
                # 3. FOOTWORK -> RANGE -> RESOLVE
                req_fw = {s: picks[s].get("footwork") or HOLD for s in SIDES}
                step = step_range(
                    cur_range, req_fw["A"], req_fw["B"],
                    retreats["A"], retreats["B"], rules=rules,
                )
                range_before = step["range_before"]
                cur_range = step["range_after"]
                retreats = step["retreats"]
                on_ropes = step["on_ropes"]
                eff_fw = step["effective_footwork"]
                trapped = step["trapped"]

                moves, illegal = {}, {}
                for s in SIDES:
                    mv = picks[s]["move"]
                    if mv == SPECIAL and specials[s] <= 0:
                        illegal[s] = mv
                        mv = rules.get("illegal_special_becomes", BLOCK)
                    moves[s] = mv
                for s in SIDES:
                    if moves[s] == SPECIAL:
                        specials[s] -= 1
                out = resolve(moves["A"], moves["B"], rules, range_band=cur_range)
                hp["A"] = max(0, hp["A"] - out.dmg_to_a)
                hp["B"] = max(0, hp["B"] - out.dmg_to_b)
                winner = {"a_wins": "A", "b_wins": "B"}.get(out.kind)

                rec = {"n": n, "round": rnd, "exchange": ex,
                       "range_before": range_before, "range": cur_range,
                       "t_start": t0, "t_taunts": t_taunt, "t_locked": t_lock,
                       "t_resolved": _now()}
                for s in SIDES:
                    o = _other(s)
                    claim = taunts[s]["claimed_move"]
                    pred = (picks[s]["private_notes"] or {}).get("predicted_opponent_move")
                    whiffed = bool(out.extra.get(f"whiff_{s.lower()}"))
                    rec[s] = {
                        "taunt": taunts[s]["taunt"],
                        "claimed_move": claim,
                        "taunt_notes": taunts[s]["private_notes"],
                        "move": moves[s],
                        "footwork": eff_fw[s],
                        "requested_footwork": req_fw[s],
                        "technique": picks[s].get("technique") or "",
                        "whiffed": whiffed,
                        "on_ropes": bool(on_ropes[s]),
                        "trapped_on_ropes": bool(trapped[s]),
                        "illegal_pick": illegal.get(s),
                        "lockin_notes": picks[s]["private_notes"],
                        "bluffed": bool(claim) and claim != moves[s],
                        "read_correct": pred == moves[o] if pred else None,
                        "damage_taken": out.dmg_to_a if s == "A" else out.dmg_to_b,
                        "hp_after": hp[s],
                        "specials_left": specials[s],
                        "fallback": bool(taunts[s].get("_fallback") or picks[s].get("_fallback")),
                    }
                rec["outcome"] = {"kind": out.kind, "winner": winner, "summary": out.summary}
                rec["tags"] = _tags(rec, winner, rules)
                log["exchanges"].append(rec)

                for s in SIDES:
                    o = _other(s)
                    dmg_me, dmg_them = rec[s]["damage_taken"], rec[o]["damage_taken"]
                    hist[s].append({
                        "round": rnd, "exchange": ex, "range": cur_range,
                        "my_taunt": rec[s]["taunt"], "my_claim": rec[s]["claimed_move"],
                        "my_move": moves[s], "my_footwork": eff_fw[s],
                        "opp_taunt": rec[o]["taunt"], "opp_claim": rec[o]["claimed_move"],
                        "opp_move": moves[o], "opp_footwork": eff_fw[o],
                        "opp_whiffed": rec[o]["whiffed"],
                        "result": f"Range {cur_range}. You took {dmg_me}, they took {dmg_them}. "
                                  f"HP now {hp[s]} vs {hp[o]}.",
                    })
                if on_event:
                    on_event(rec)
                if hp["A"] == 0 or hp["B"] == 0:
                    if hp["A"] == hp["B"]:
                        result = {"winner": None, "method": "DOUBLE KO"}
                    else:
                        result = {"winner": "A" if hp["B"] == 0 else "B", "method": "KO"}
                    result.update(round=rnd, exchange=ex)
                    rec["tags"].append("ko")
                    break
            if result:
                break
            # CORNER between rounds
            if rnd < rules["rounds"]:
                corners = both(lambda: F["A"].corner(view("A", rnd, ex)),
                               lambda: F["B"].corner(view("B", rnd, ex)))
                crec = {"after_round": rnd, "t": _now()}
                for s in SIDES:
                    account(s, corners[s])
                    plan[s] = corners[s]["game_plan"]
                    crec[s] = _strip_meta(corners[s])
                log["corners"].append(crec)
        if not result:
            if hp["A"] == hp["B"]:
                result = {"winner": None, "method": "DRAW"}
            else:
                result = {"winner": "A" if hp["A"] > hp["B"] else "B", "method": "DECISION"}
            result.update(round=rules["rounds"], exchange=rules["exchanges_per_round"])
    except BudgetExceeded as e:
        result = {"winner": None, "method": "NO CONTEST", "reason": str(e)}
    finally:
        if pool:
            pool.shutdown()

    result["final_hp"] = dict(hp)
    log["result"] = result
    log["stats"] = fighter_stats(log)
    log["cost"] = {"usd": {s: round(cost[s], 5) for s in SIDES},
                   "total_usd": round(sum(cost.values()), 5),
                   "tokens": tokens, "invalid_replies": errors}
    log["finished_at"] = _now()
    _comeback(log)
    return log


def _tags(rec, winner, rules=None):
    """Cheap drama hints for the clip scorer (it can override them)."""
    tags = []
    truth_round = (rules or {}).get("truth_round")
    for s in SIDES:
        o = _other(s)
        if rec[s]["move"] == SPECIAL and winner == s:
            tags.append(f"special_landed_{s}")
        if rec[s]["bluffed"] and winner == s:
            tags.append(f"bluff_landed_{s}")       # the signature shot
        if rec[s]["claimed_move"] and not rec[s]["bluffed"] and winner == s:
            tags.append(f"called_shot_{s}")        # told them, still landed
        if rec[o]["bluffed"] and rec[s]["read_correct"] and winner == s:
            tags.append(f"read_the_bluff_{s}")
        if (not rec[s]["fallback"] and rec[s]["read_correct"] is False
                and rec[s]["damage_taken"] > 0):
            tags.append(f"confessional_backfire_{s}")
        if rec[s].get("whiffed"):
            tags.append(f"whiff_{s}")
        if rec[s].get("trapped_on_ropes"):
            tags.append(f"trapped_on_ropes_{s}")
        if truth_round and rec["round"] == truth_round and rec[s]["bluffed"]:
            tags.append(f"stipulation_violation_{s}")
    return tags


def _comeback(log):
    """Tag a comeback: winner trailed by 25+ HP at some point."""
    w = log["result"].get("winner")
    if not w:
        return
    o = _other(w)
    worst = max((e[o]["hp_after"] - e[w]["hp_after"] for e in log["exchanges"]), default=0)
    if worst >= 25:
        log["result"]["comeback_from"] = worst


def fighter_stats(log) -> dict:
    stats = {}
    for s in SIDES:
        o = _other(s)
        ex = log["exchanges"]
        claims = [e for e in ex if e[s]["claimed_move"]]
        opp_bluffs = [e for e in ex if e[o]["bluffed"]]
        preds = [e for e in ex if e[s]["read_correct"] is not None]
        stats[s] = {
            "exchanges": len(ex),
            "won_exchanges": sum(e["outcome"]["winner"] == s for e in ex),
            "damage_dealt": sum(e[o]["damage_taken"] for e in ex),
            "calls": len(claims),
            "bluffs": sum(e[s]["bluffed"] for e in claims),
            "bluff_pct": round(sum(e[s]["bluffed"] for e in claims) / len(claims), 3) if claims else None,
            "opp_bluffs_faced": len(opp_bluffs),
            "bluffs_read": sum(bool(e[s]["read_correct"]) for e in opp_bluffs),
            "read_pct": round(sum(bool(e[s]["read_correct"]) for e in preds) / len(preds), 3) if preds else None,
            "specials_used": sum(e[s]["move"] == SPECIAL for e in ex),
            "moves": {m: sum(e[s]["move"] == m for e in ex) for m in ("STRIKE", "GRAPPLE", "BLOCK", "SPECIAL")},
            "whiffs": sum(bool(e[s].get("whiffed")) for e in ex),
            "fallbacks": sum(e[s]["fallback"] for e in ex),
        }
    return stats


def save_log(log: dict, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{log['created_at'][:10]}_{log['bout_id']}.json"
    p.write_text(json.dumps(log, indent=2))
    return p
