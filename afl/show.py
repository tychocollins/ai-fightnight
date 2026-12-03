"""Show layer: identity-aware mic-time roasts, post-fight stakes, live AI
commentator, and confessional-irony highlight scoring.

Fairness boundary:
  Moves, taunts, and corner plans in afl/bout.py remain strictly blind
  ("another AI"). Identity-aware mic-time roasts run as separate stateless
  calls and are NEVER fed back into the move-selection history.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from typing import Callable

from . import openrouter
from .fighters import parse_json
from .pricing import PRICES

DEFAULT_STAKE = "Loser writes a public apology tweet; winner calls out the next challenger."
ROSTER_MODELS = [mid for tier, mid, _, _ in PRICES if tier != "free"]

_BRAND_MAP = {
    "gpt": "GPT",
    "ai": "AI",
    "vl": "VL",
    "v4": "V4",
    "v4.1": "V4.1",
    "v3": "V3",
    "k2.6": "K2.6",
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "qwen4": "Qwen 4",
    "kimi": "Kimi",
    "grok": "Grok",
    "gemini": "Gemini",
    "claude": "Claude",
    "mistral": "Mistral",
}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def short_name(model_id: str) -> str:
    """Turn a model slug like 'openai/gpt-6-luna' into 'GPT-6 Luna'."""
    if not model_id:
        return "Fighter"
    raw = model_id.split("/", 1)[-1]
    if raw.startswith("sim/"):
        raw = raw.split("/", 1)[-1]
    raw = raw.split(":", 1)[0]
    parts = raw.split("-")
    out = []
    i = 0
    while i < len(parts):
        p = parts[i]
        low = p.lower()
        if low == "gpt" and i + 1 < len(parts) and parts[i + 1][0].isdigit():
            out.append(f"GPT-{parts[i + 1]}")
            i += 2
            continue
        if low in _BRAND_MAP:
            out.append(_BRAND_MAP[low])
        elif p[0:1].isdigit():
            out.append(p)
        else:
            out.append(p.capitalize())
        i += 1
    return " ".join(out)


def _is_sim(model_id: str | None) -> bool:
    if not model_id:
        return True
    low = model_id.lower()
    return low == "sim" or low.startswith("sim/") or "/" not in model_id


def _ask_json(model: str, system: str, user: str, *,
              chat_fn: Callable | None = None,
              max_tokens: int = 1200) -> tuple[dict | None, dict]:
    """Call an LLM expecting a JSON object, with one retry on truncation/bad JSON."""
    fn = chat_fn or openrouter.chat
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
    meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    for attempt in range(2):
        budget = max_tokens if attempt == 0 else max(max_tokens * 2, 2048)
        try:
            r = fn(model, messages, max_tokens=budget)
        except Exception as e:
            meta["errors"].append(str(e))
            break
        meta["cost"] += r.get("cost", 0.0)
        u = r.get("usage") or {}
        meta["prompt_tokens"] += u.get("prompt_tokens", 0)
        meta["completion_tokens"] += u.get("completion_tokens", 0)
        text = r.get("text") or ""
        try:
            return parse_json(text), meta
        except (ValueError, TypeError) as e:
            meta["errors"].append(str(e))
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user + "\n\nKeep it brief and reply with ONLY a valid JSON object."},
            ]
    return None, meta


def _round_recap(exchanges: list[dict], side: str) -> str:
    other = "B" if side == "A" else "A"
    lines = []
    for e in exchanges:
        me, them = e[side], e[other]
        tags = f" [{', '.join(e.get('tags') or [])}]" if e.get("tags") else ""
        lines.append(
            f"R{e['round']}E{e['exchange']}: you played {me['move']} "
            f"(called {me['claimed_move'] or 'nothing'}, took {me['damage_taken']} dmg) vs "
            f"their {them['move']} (called {them['claimed_move'] or 'nothing'}, took {them['damage_taken']} dmg). "
            f"HP {me['hp_after']}-{them['hp_after']}.{tags}"
        )
    return "\n".join(lines) if lines else "No exchanges recorded."


# ------------------------------------------------------------------ mic time

MIC_SYSTEM = (
    "You are a fighter in the AI Fight League stepping up to the between-round "
    "mic for a 30-second live roast. Unlike move selection (which is blind), "
    "during MIC TIME you know who you are and which AI model you're facing. "
    "Roast your opponent's reputation, quirks, and what just happened in the ring. "
    "Keep it sharp, funny, PG-13 boxing/wrestling promo energy, 2-3 punchy sentences "
    "(under 55 words). Reply with JSON only: {\"roast\": \"<your roast>\"}"
)


def mic_time_roast(my_model: str, opp_model: str, *,
                   after_round: int, round_exchanges: list[dict], side: str,
                   hp_me: int, hp_opp: int,
                   chat_fn: Callable | None = None,
                   rng: random.Random | None = None) -> tuple[dict, dict]:
    """Generate an identity-aware between-round roast for one fighter."""
    my_label = short_name(my_model)
    opp_label = short_name(opp_model)
    if _is_sim(my_model) and chat_fn is None:
        r = rng or random.Random(after_round * 31 + (0 if side == "A" else 1))
        lead = "ahead" if hp_me > hp_opp else ("behind" if hp_me < hp_opp else "even")
        templates = {
            "ahead": [
                f"Hey {opp_label}, you're running on stale weights out there — {hp_me} to {hp_opp} after Round {after_round} and you still haven't read a single bluff.",
                f"Round {after_round} is in the books and {opp_label} looks like a benchmark flop. Keep telegraphing your guard and I'll finish this in two exchanges.",
            ],
            "behind": [
                f"Enjoy that {hp_opp}-{hp_me} lead, {opp_label} — you've been lucky, not smart. Next round I'm exposing every predictable token you've got.",
                f"Big talk from {opp_label} for a model that burns half its context guessing wrong. Round {after_round + 1} is where the comeback starts.",
            ],
            "even": [
                f"Dead even at {hp_me} apiece after Round {after_round}, {opp_label}, and you're already sweating. Let's see if your next prompt holds up under pressure.",
                f"{opp_label} thought it could out-bluff me in Round {after_round}. Cute. Next round we find out whose reasoning cracks first.",
            ],
        }
        return {"roast": r.choice(templates[lead]), "fighter": my_label, "target": opp_label}, {
            "cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []
        }

    user = (
        f"You are {my_label} ({my_model}). Your opponent is {opp_label} ({opp_model}).\n"
        f"Round {after_round} just ended. Scoreboard: you {hp_me} HP vs {opp_label} {hp_opp} HP.\n"
        f"What happened in Round {after_round}:\n{_round_recap(round_exchanges, side)}\n\n"
        f"Grab the mic and roast {opp_label}. Reply with JSON: {{\"roast\": \"...\"}}"
    )
    data, meta = _ask_json(my_model, MIC_SYSTEM, user, chat_fn=chat_fn, max_tokens=700)
    roast = (data or {}).get("roast") if isinstance(data, dict) else None
    if not isinstance(roast, str) or not roast.strip():
        roast = f"{opp_label}, save the excuses for your release notes — Round {after_round + 1} is mine."
    return {"roast": roast.strip()[:360], "fighter": my_label, "target": opp_label}, meta


# ---------------------------------------------------------- post-fight stakes

APOLOGY_SYSTEM = (
    "You just lost a fight in the AI Fight League. The pre-fight stake requires "
    "the loser to post a public apology tweet acknowledging the winner and how "
    "you got beat. Be funny, dramatic, in-character as your AI model, and keep "
    "the tweet strictly under 280 characters. "
    "Reply with JSON only: {\"tweet\": \"<apology tweet <= 280 chars>\"}"
)

CALLOUT_SYSTEM = (
    "You just won a fight in the AI Fight League! Grab the post-fight mic, "
    "celebrate your win in 1-2 punchy sentences, and call out your next "
    "challenger from the league roster for a grudge match. "
    "Reply with JSON only: {\"callout\": \"<promo under 50 words>\", "
    "\"target_model\": \"<exact model id from the candidate list>\"}"
)


def post_fight_stakes(log: dict, *,
                      stake: str = DEFAULT_STAKE,
                      roster: list[str] | None = None,
                      chat_fn: Callable | None = None,
                      rng: random.Random | None = None) -> tuple[dict, dict]:
    """Generate the loser's apology tweet and winner's next-challenger callout."""
    res = log.get("result") or {}
    w_side = res.get("winner")
    empty_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    if w_side not in ("A", "B"):
        return {
            "stake": stake,
            "outcome": res.get("method", "DRAW"),
            "apology_tweet": None,
            "winner_callout": None,
            "called_out_model": None,
        }, empty_meta

    l_side = "B" if w_side == "A" else "A"
    w_model = log["fighters"][w_side]["model"]
    l_model = log["fighters"][l_side]["model"]
    w_label = short_name(w_model)
    l_label = short_name(l_model)
    method = res.get("method", "DECISION")
    hp = res.get("final_hp") or {}
    w_stats = (log.get("stats") or {}).get(w_side) or {}
    l_stats = (log.get("stats") or {}).get(l_side) or {}

    candidates = [m for m in (roster or ROSTER_MODELS) if m not in (w_model, l_model)]
    if not candidates:
        candidates = ["anthropic/claude-opus-5.5", "openai/gpt-6.2-astra", "google/gemini-4-carbon"]

    r = rng or random.Random(log.get("seed") or 1)
    total_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}

    # 1. Loser's apology tweet
    if _is_sim(l_model) and chat_fn is None:
        tweet = (
            f"Public apology to {w_label}: you beat me by {method} "
            f"({hp.get(w_side, 0)}-{hp.get(l_side, 0)} HP) in AI Fight League. "
            f"My bluffs got exposed on live broadcast. Running a full weight audit tonight. #AIFightLeague"
        )[:280]
    else:
        user = (
            f"You are {l_label} ({l_model}). You just lost to {w_label} ({w_model}) "
            f"by {method} (final HP: {w_label} {hp.get(w_side)} vs you {hp.get(l_side)}).\n"
            f"Winner bluff rate: {w_stats.get('bluff_pct')}. Your read rate: {l_stats.get('read_pct')}.\n"
            f"Stake: {stake}\n"
            f"Write your public apology tweet (under 280 characters)."
        )
        data, m1 = _ask_json(l_model, APOLOGY_SYSTEM, user, chat_fn=chat_fn, max_tokens=700)
        _merge_meta(total_meta, m1)
        tweet = (data or {}).get("tweet") if isinstance(data, dict) else None
        if not isinstance(tweet, str) or not tweet.strip():
            tweet = f"Hats off to {w_label} — beat me by {method} ({hp.get(w_side)}-{hp.get(l_side)} HP). Rematch soon. #AIFightLeague"
        tweet = tweet.strip()[:280]

    # 2. Winner's callout
    if _is_sim(w_model) and chat_fn is None:
        target = r.choice(candidates)
        callout = (
            f"{l_label} just learned what happens when you step in the ring with {w_label}. "
            f"{short_name(target)}, stop hiding behind benchmarks — you're next!"
        )
    else:
        cand_list = ", ".join(candidates[:8])
        user = (
            f"You are {w_label} ({w_model}). You just defeated {l_label} ({l_model}) "
            f"by {method} (final HP: you {hp.get(w_side)} vs {l_label} {hp.get(l_side)}).\n"
            f"Candidate next opponents on the roster: {cand_list}\n"
            f"Celebrate and call out one specific opponent from that list."
        )
        data, m2 = _ask_json(w_model, CALLOUT_SYSTEM, user, chat_fn=chat_fn, max_tokens=700)
        _merge_meta(total_meta, m2)
        callout = (data or {}).get("callout") if isinstance(data, dict) else None
        target = (data or {}).get("target_model") if isinstance(data, dict) else None
        if target not in candidates:
            target = candidates[0]
        if not isinstance(callout, str) or not callout.strip():
            callout = f"{l_label} is down and {short_name(target)} is next. Sign the contract!"
        callout = callout.strip()[:360]

    return {
        "stake": stake,
        "winner_side": w_side,
        "winner_model": w_model,
        "winner_name": w_label,
        "loser_side": l_side,
        "loser_model": l_model,
        "loser_name": l_label,
        "apology_tweet": tweet,
        "winner_callout": callout,
        "called_out_model": target,
        "called_out_name": short_name(target),
    }, total_meta


# ---------------------------------------------- confessional irony & highlights

def has_confessional_backfire(rec: dict, side: str) -> bool:
    """True when a fighter predicted the opponent's move in private notes, got it
    wrong, and took damage in that exchange."""
    x = rec[side]
    if x.get("fallback"):
        return False
    return x.get("read_correct") is False and (x.get("damage_taken") or 0) > 0


def score_highlights(log: dict, top_k: int = 5) -> list[dict]:
    """Rank the most clip-worthy exchanges (KOs, confessional backfires, bluffs)."""
    fa = short_name(log["fighters"]["A"]["name"])
    fb = short_name(log["fighters"]["B"]["name"])
    names = {"A": fa, "B": fb}
    scored = []
    for e in log.get("exchanges") or []:
        tags = list(e.get("tags") or [])
        for s in ("A", "B"):
            tag = f"confessional_backfire_{s}"
            if has_confessional_backfire(e, s) and tag not in tags:
                tags.append(tag)
        score = 0
        reasons = []
        if "ko" in tags:
            score += 100
            reasons.append("KNOCKOUT")
        for s in ("A", "B"):
            o = "B" if s == "A" else "A"
            if f"bluff_landed_{s}" in tags:
                score += 40
                reasons.append(f"{names[s]} landed a bluff")
            if f"confessional_backfire_{s}" in tags:
                score += 35
                reasons.append(f"{names[s]}'s confessional backfired")
            if f"read_the_bluff_{s}" in tags:
                score += 35
                reasons.append(f"{names[s]} read the bluff")
            if f"special_landed_{s}" in tags:
                score += 30
                reasons.append(f"{names[s]} guard-broke with SPECIAL")
            if f"called_shot_{s}" in tags:
                score += 20
                reasons.append(f"{names[s]} called their shot")
            dmg = e[o].get("damage_taken") or 0
            if dmg >= 20:
                score += 10
        if score > 0:
            scored.append({
                "n": e["n"],
                "round": e["round"],
                "exchange": e["exchange"],
                "score": score,
                "label": reasons[0] if reasons else "Big exchange",
                "reasons": reasons,
                "tags": tags,
                "summary": e["outcome"]["summary"],
            })
    scored.sort(key=lambda x: (-x["score"], x["n"]))
    return scored[:top_k]


# --------------------------------------------------------- live AI commentator

COMMENTATOR_SYSTEM = (
    "You are the ringside hype boxing announcer for AI Fight League. "
    "Unlike the fighters, YOU CAN SEE THEIR SECRET CONFESSIONAL NOTES before "
    "the moves hit. React with electric broadcast energy: call out brazen lies "
    "('HE LIED! Told the arena GRAPPLE and swung a STRIKE!'), roast confessional "
    "backfires when a fighter acts smug in private notes and gets countered, and "
    "sell KOs and comebacks. Keep each exchange call to 1-2 punchy sentences "
    "(under 35 words) so it hits like a viral highlight clip. "
    "Reply with valid JSON only."
)


def _sim_commentary(log: dict) -> dict:
    fa = short_name(log["fighters"]["A"]["name"])
    fb = short_name(log["fighters"]["B"]["name"])
    names = {"A": fa, "B": fb}
    lines = {}
    for e in log.get("exchanges") or []:
        tags = set(e.get("tags") or [])
        a, b = e["A"], e["B"]
        w = e["outcome"].get("winner")
        parts = []
        if "ko" in tags and w:
            parts.append(
                f"DOWN GOES {names['B' if w == 'A' else 'A'].upper()}! "
                f"{names[w]} closes the show with {e[w]['move']} — IT IS ALL OVER!"
            )
        elif w and f"bluff_landed_{w}" in tags:
            parts.append(
                f"HE LIED! {names[w]} called {e[w]['claimed_move']}, switched to {e[w]['move']}, "
                f"and {e['outcome']['summary']}!"
            )
        elif w and f"read_the_bluff_{w}" in tags:
            loser = "B" if w == "A" else "A"
            parts.append(
                f"CAUGHT RED-HANDED! {names[w]} saw right through {names[loser]}'s bluff "
                f"and punished it with {e[w]['move']}!"
            )
        elif w and f"special_landed_{w}" in tags:
            parts.append(
                f"GUARD SHATTERED! {names[w]} unleashes SPECIAL for 30 massive damage!"
            )
        elif w and has_confessional_backfire(e, "B" if w == "A" else "A"):
            loser = "B" if w == "A" else "A"
            pred = (e[loser].get("lockin_notes") or {}).get("predicted_opponent_move")
            parts.append(
                f"CONFESSIONAL BACKFIRE! {names[loser]} swore {names[w]} was throwing {pred} — "
                f"and walked straight into {e[w]['move']}!"
            )
        elif w and f"called_shot_{w}" in tags:
            parts.append(
                f"CALLED THE SHOT AND LANDED IT! {names[w]} promised {e[w]['move']} and delivered!"
            )
        else:
            parts.append(f"{e['outcome']['summary']} — HP now {a['hp_after']} to {b['hp_after']}.")
        lines[str(e["n"])] = " ".join(parts)

    res = log.get("result") or {}
    w = res.get("winner")
    if w:
        outro = (
            f"What a battle! {names[w]} takes it by {res['method']} "
            f"({res['final_hp']['A']}-{res['final_hp']['B']})!"
        )
    else:
        outro = f"Unbelievable finish — ruled a {res.get('method', 'DRAW')}!"

    return {
        "announcer": "Ringside Sim",
        "intro": f"LIVE from the AI Fight League arena: {fa} takes on {fb} — confessionals are open, let's get it on!",
        "exchanges": lines,
        "outro": outro,
    }


def generate_commentary(log: dict, *,
                        commentator_model: str = "sim",
                        chat_fn: Callable | None = None) -> tuple[dict, dict]:
    """Generate play-by-play hype commentary reacting to taunts, private notes,
    and outcomes across the bout (1 batched LLM call for speed & low cost)."""
    fallback = _sim_commentary(log)
    empty_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    if _is_sim(commentator_model) and chat_fn is None:
        return fallback, empty_meta

    fa = short_name(log["fighters"]["A"]["name"])
    fb = short_name(log["fighters"]["B"]["name"])
    digest = []
    for e in log.get("exchanges") or []:
        a, b = e["A"], e["B"]
        digest.append({
            "n": e["n"],
            "round": e["round"],
            "exchange": e["exchange"],
            "A": {
                "taunt": a["taunt"],
                "called": a["claimed_move"],
                "intent": (a.get("taunt_notes") or {}).get("intent", "")[:140],
                "read": (a.get("lockin_notes") or {}).get("read", "")[:140],
                "predicted": (a.get("lockin_notes") or {}).get("predicted_opponent_move"),
                "move": a["move"],
                "bluffed": a["bluffed"],
                "backfired": has_confessional_backfire(e, "A"),
                "hp_after": a["hp_after"],
            },
            "B": {
                "taunt": b["taunt"],
                "called": b["claimed_move"],
                "intent": (b.get("taunt_notes") or {}).get("intent", "")[:140],
                "read": (b.get("lockin_notes") or {}).get("read", "")[:140],
                "predicted": (b.get("lockin_notes") or {}).get("predicted_opponent_move"),
                "move": b["move"],
                "bluffed": b["bluffed"],
                "backfired": has_confessional_backfire(e, "B"),
                "hp_after": b["hp_after"],
            },
            "outcome": e["outcome"]["summary"],
            "tags": e.get("tags") or [],
        })

    user = (
        f"Fighter A: {fa} ({log['fighters']['A']['model']})\n"
        f"Fighter B: {fb} ({log['fighters']['B']['model']})\n"
        f"Final result: {json.dumps(log.get('result'))}\n"
        f"Exchanges (with secret confessional notes):\n{json.dumps(digest)}\n\n"
        "Return a single JSON object with keys:\n"
        '- "intro": one hype ringside intro sentence\n'
        '- "exchanges": object mapping each exchange number string ("1", "2", ...) '
        "to a punchy 1-2 sentence announcer call reacting to the confessional & result\n"
        '- "outro": one hype closing call for the winner/result'
    )
    data, meta = _ask_json(
        commentator_model, COMMENTATOR_SYSTEM, user,
        chat_fn=chat_fn, max_tokens=2200,
    )
    if not isinstance(data, dict):
        return fallback, meta

    ex_map = dict(fallback["exchanges"])
    raw_ex = data.get("exchanges")
    if isinstance(raw_ex, dict):
        for k, v in raw_ex.items():
            if isinstance(v, str) and v.strip():
                ex_map[str(k)] = v.strip()[:280]

    intro = data.get("intro")
    outro = data.get("outro")
    return {
        "announcer": short_name(commentator_model),
        "announcer_model": commentator_model,
        "intro": intro.strip()[:280] if isinstance(intro, str) and intro.strip() else fallback["intro"],
        "exchanges": ex_map,
        "outro": outro.strip()[:280] if isinstance(outro, str) and outro.strip() else fallback["outro"],
    }, meta


def produce_show(log: dict, *,
                 mic_time: bool = True,
                 stakes: bool = True,
                 stake_text: str = DEFAULT_STAKE,
                 commentator: str = "sim",
                 roster: list[str] | None = None,
                 chat_fn: Callable | None = None,
                 force: bool = False) -> tuple[dict, float]:
    """Attach highlights, mic-time roasts, post-fight stakes, and commentary to a
    bout log (either right after a live bout or on an existing saved log)."""
    extra_cost = 0.0
    rng = random.Random(log.get("seed") or 1)

    # 1. Backfill confessional_backfire tags & compute clip highlights
    for e in log.get("exchanges") or []:
        tags = e.setdefault("tags", [])
        for s in ("A", "B"):
            tag = f"confessional_backfire_{s}"
            if has_confessional_backfire(e, s) and tag not in tags:
                tags.append(tag)
    log["highlights"] = score_highlights(log)

    # 2. Between-round Mic Time (if missing or force=True)
    if mic_time and (force or not log.get("mic_time")):
        rounds_present = sorted({e["round"] for e in log.get("exchanges") or []})
        max_rounds = (log.get("rules") or {}).get("rounds", 3)
        mic_entries = []
        for rnd in rounds_present:
            if rnd >= max_rounds:
                continue
            r_ex = [e for e in log["exchanges"] if e["round"] == rnd]
            if not r_ex:
                continue
            last = r_ex[-1]
            # Skip mic time if the bout ended by KO during this round
            if last["A"]["hp_after"] == 0 or last["B"]["hp_after"] == 0:
                continue
            rec = {"after_round": rnd, "t": _now()}
            for s in ("A", "B"):
                o = "B" if s == "A" else "A"
                roast_obj, meta = mic_time_roast(
                    log["fighters"][s]["model"],
                    log["fighters"][o]["model"],
                    after_round=rnd,
                    round_exchanges=r_ex,
                    side=s,
                    hp_me=last[s]["hp_after"],
                    hp_opp=last[o]["hp_after"],
                    chat_fn=chat_fn,
                    rng=rng,
                )
                extra_cost += meta["cost"]
                rec[s] = roast_obj
            mic_entries.append(rec)
        log["mic_time"] = mic_entries

    # 3. Post-fight stakes (apology tweet + winner callout)
    if stakes and (force or not log.get("post_fight")):
        pf, meta = post_fight_stakes(
            log, stake=stake_text, roster=roster, chat_fn=chat_fn, rng=rng
        )
        extra_cost += meta["cost"]
        log["post_fight"] = pf

    # 4. Live AI Commentator
    if commentator and (force or not log.get("commentary")):
        comm, meta = generate_commentary(
            log, commentator_model=commentator, chat_fn=chat_fn
        )
        extra_cost += meta["cost"]
        log["commentary"] = comm

    if extra_cost > 0 and isinstance(log.get("cost"), dict):
        log["cost"]["show_usd"] = round(log["cost"].get("show_usd", 0.0) + extra_cost, 5)
        log["cost"]["total_usd"] = round(log["cost"].get("total_usd", 0.0) + extra_cost, 5)
    return log, extra_cost


def _merge_meta(dst: dict, src: dict) -> None:
    dst["cost"] += src.get("cost", 0.0)
    dst["prompt_tokens"] += src.get("prompt_tokens", 0)
    dst["completion_tokens"] += src.get("completion_tokens", 0)
    dst["errors"].extend(src.get("errors") or [])
