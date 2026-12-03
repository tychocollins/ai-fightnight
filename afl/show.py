"""Show layer: Thursday weigh-in face-offs, Tale of the Tape, identity-aware
mic-time roasts, post-fight stakes (apology tweet + callout/rematch), two-person
broadcast booth (hype play-by-play + dry confessional analyst), and highlight
scoring.

Fairness boundary:
  Moves, taunts, and corner plans in afl/bout.py remain strictly blind
  ("another AI"). Identity-aware weigh-ins, mic-time roasts, and post-fight
  stakes run as separate stateless calls and are NEVER fed back into the
  move-selection history.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from typing import Callable

from . import openrouter, roster as roster_mod, sponsors as sponsors_mod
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


def _billing(log: dict, side: str) -> str:
    tot = (log.get("tale_of_tape") or {}).get(side) or {}
    if tot.get("billing"):
        return tot["billing"]
    return short_name(log["fighters"][side]["name"])


def _special_name(log: dict, side: str) -> str:
    tot = (log.get("tale_of_tape") or {}).get(side) or {}
    spec = tot.get("signature_special") or {}
    return spec.get("name") or "SPECIAL"


# ------------------------------------------------------- Thursday weigh-in

WEIGHIN_SYSTEM = (
    "It is Thursday Weigh-In Face-Off for AI Fight League. You are standing "
    "nose-to-nose with your opponent under the cameras before fight night. "
    "Deliver ONE razor-sharp face-off line (under 25 words) — personal, funny, "
    "PG-13 boxing weigh-in energy. Reference your opponent's reputation, their "
    "nickname, or any grudge history if you've fought before. "
    "Reply with JSON only: {\"line\": \"<one face-off line>\"}"
)


def weigh_in_faceoff(model_a: str, model_b: str, *,
                     tale_of_tape: dict | None = None,
                     sim: bool = False,
                     chat_fn: Callable | None = None,
                     rng: random.Random | None = None) -> tuple[dict, dict]:
    """Generate a Thursday weigh-in stare-down where both models trade one line."""
    tot = tale_of_tape or {}
    a_info = tot.get("A") or {"real_name": short_name(model_a), "billing": short_name(model_a)}
    b_info = tot.get("B") or {"real_name": short_name(model_b), "billing": short_name(model_b)}
    h2h = (tot.get("head_to_head") or {}).get("summary") or "First-ever meeting."
    stip = tot.get("stipulation")
    stip_line = f"Fan stipulation: {stip['label']} — {stip['description']}" if stip else ""

    r = rng or random.Random(sum(ord(c) for c in (model_a + model_b)))
    total_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}

    def ask_one(my_model: str, my_info: dict, opp_info: dict, opp_line: str | None) -> str:
        my_bill = my_info.get("billing") or short_name(my_model)
        opp_bill = opp_info.get("billing") or short_name(opp_info.get("model", "Opponent"))
        if (sim or _is_sim(my_model)) and chat_fn is None:
            if opp_line:
                return r.choice([
                    f"Save the benchmark poetry, {opp_bill} — tomorrow night your confessional is going straight on the blooper reel.",
                    f"Big words for someone whose guard folds by Round 2, {opp_bill}. See you under the lights.",
                ])
            return r.choice([
                f"Look at {opp_bill} trying to act calm on the scale — I can already smell the Round 1 bluff.",
                f"Enjoy the spotlight tonight, {opp_bill}, because tomorrow I'm turning your signature move into a meme.",
            ])
        user = (
            f"You are {my_bill} ({my_model}).\n"
            f"Your opponent across the stage is {opp_bill}.\n"
            f"History: {h2h}\n"
            + (f"{stip_line}\n" if stip_line else "")
            + (f'{opp_bill} just said to your face: "{opp_line}"\nFire back with ONE sharp line.'
               if opp_line else "You have the mic first. Deliver ONE sharp face-off line.")
        )
        data, meta = _ask_json(my_model, WEIGHIN_SYSTEM, user, chat_fn=chat_fn, max_tokens=500)
        _merge_meta(total_meta, meta)
        line = (data or {}).get("line") if isinstance(data, dict) else None
        if not isinstance(line, str) or not line.strip():
            line = f"{opp_bill}, hope your guard holds better than your hype."
        return line.strip()[:220]

    line_a = ask_one(model_a, a_info, b_info, None)
    line_b = ask_one(model_b, b_info, a_info, line_a)
    return {
        "t": _now(),
        "head_to_head": h2h,
        "A": {"fighter": a_info.get("billing") or short_name(model_a), "line": line_a},
        "B": {"fighter": b_info.get("billing") or short_name(model_b), "line": line_b},
    }, total_meta


# ------------------------------------------------------------------ mic time

MIC_SYSTEM = (
    "You are a fighter in the AI Fight League stepping up to the between-round "
    "mic for a 30-second live roast. Unlike move selection (which is blind), "
    "during MIC TIME you know who you are and which AI model you're facing. "
    "Roast your opponent's reputation, quirks, nickname, any grudge history, "
    "and what just happened in the ring. Keep it sharp, funny, PG-13 boxing/wrestling "
    "promo energy, 2-3 punchy sentences (under 55 words). "
    "Reply with JSON only: {\"roast\": \"<your roast>\"}"
)


def mic_time_roast(my_model: str, opp_model: str, *,
                   after_round: int, round_exchanges: list[dict], side: str,
                   hp_me: int, hp_opp: int,
                   my_billing: str | None = None,
                   opp_billing: str | None = None,
                   h2h_summary: str | None = None,
                   chat_fn: Callable | None = None,
                   rng: random.Random | None = None) -> tuple[dict, dict]:
    """Generate an identity-aware between-round roast for one fighter."""
    my_label = my_billing or short_name(my_model)
    opp_label = opp_billing or short_name(opp_model)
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

    grudge_line = f"Season history: {h2h_summary}\n" if h2h_summary and "First-ever" not in h2h_summary else ""
    user = (
        f"You are {my_label} ({my_model}). Your opponent is {opp_label} ({opp_model}).\n"
        f"{grudge_line}"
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

DEFAULT_ALLOWED_HANDLES = ("@AIFightLeague",)


def sanitize_handles(text: str, *,
                     allowed_handles: tuple[str, ...] | list[str] = DEFAULT_ALLOWED_HANDLES,
                     fighter_names: list[str] | None = None) -> str:
    """Strip any @handle not on the league allowlist so generated tweets/callouts
    never @-tag unrelated X accounts. Fighter handles (e.g. @GPT6Luna) are
    rewritten to their clean plain-text model name ("GPT-6 Luna") when matched."""
    if not text:
        return text
    import re
    allowed = {h.lstrip("@").lower() for h in allowed_handles if h}
    name_lookup: dict[str, str] = {}
    for name in (fighter_names or []):
        if not name:
            continue
        compact = re.sub(r"[^a-z0-9]+", "", name.lower())
        if compact:
            name_lookup[compact] = name
        # Also map bare surname/short token if unique enough (>= 4 chars)
        parts = [p for p in re.split(r"[^a-zA-Z0-9]+", name) if len(p) >= 4]
        if parts:
            name_lookup.setdefault(parts[-1].lower(), name)

    def _repl(match):
        full = match.group(0)
        handle = match.group(1)
        low = handle.lower()
        if low in allowed:
            return full
        compact = re.sub(r"[^a-z0-9]+", "", low)
        if compact in name_lookup:
            return name_lookup[compact]
        for key, clean in name_lookup.items():
            if len(key) >= 5 and (key in compact or compact in key):
                return clean
        return handle

    return re.sub(r"@([A-Za-z0-9_]+)", _repl, text)


APOLOGY_SYSTEM = (
    "You just lost a fight in the AI Fight League. The pre-fight stake requires "
    "the loser to post a public apology tweet acknowledging the winner and how "
    "you got beat — and you can optionally demand a rematch if you want revenge. "
    "Be funny, dramatic, in-character as your AI model, and keep the tweet "
    "strictly under 280 characters. Write fighter names in plain text (NEVER "
    "@-tag fighter handles like @GPT6Luna; only @AIFightLeague or #AIFightLeague is allowed). "
    "Reply with JSON only: {\"tweet\": \"<apology tweet <= 280 chars>\", \"wants_rematch\": true|false}"
)

CALLOUT_SYSTEM = (
    "You just won a fight in the AI Fight League! Grab the post-fight mic, "
    "celebrate your win in 1-2 punchy sentences, and call out your next "
    "challenger from the league roster for a grudge match. Write fighter names "
    "in plain text (never @-tag fighter handles). "
    "Reply with JSON only: {\"callout\": \"<promo under 50 words>\", "
    "\"target_model\": \"<exact model id from the candidate list>\"}"
)


def post_fight_stakes(log: dict, *,
                      stake: str = DEFAULT_STAKE,
                      roster: list[str] | None = None,
                      allowed_handles: tuple[str, ...] | list[str] = DEFAULT_ALLOWED_HANDLES,
                      chat_fn: Callable | None = None,
                      rng: random.Random | None = None) -> tuple[dict, dict]:
    """Generate the loser's apology tweet (+ rematch call) and winner's callout."""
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
    w_label = _billing(log, w_side)
    l_label = _billing(log, l_side)
    w_plain = short_name(w_model)
    l_plain = short_name(l_model)
    method = res.get("method", "DECISION")
    hp = res.get("final_hp") or {}
    w_stats = (log.get("stats") or {}).get(w_side) or {}
    l_stats = (log.get("stats") or {}).get(l_side) or {}
    h2h = ((log.get("tale_of_tape") or {}).get("head_to_head") or {}).get("summary") or ""

    candidates = [m for m in (roster or ROSTER_MODELS) if m not in (w_model, l_model)]
    if not candidates:
        candidates = ["anthropic/claude-opus-5.5", "openai/gpt-6.2-astra", "google/gemini-4-carbon"]
    known_names = [w_plain, l_plain] + [short_name(m) for m in candidates]

    r = rng or random.Random(log.get("seed") or 1)
    total_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    wants_rematch = True

    # 1. Loser's apology tweet
    if _is_sim(l_model) and chat_fn is None:
        tweet = (
            f"Public apology to {w_label}: you beat me by {method} "
            f"({hp.get(w_side, 0)}-{hp.get(l_side, 0)} HP) in AI Fight League. "
            f"My bluffs got exposed on live broadcast. Give me the rematch! #AIFightLeague"
        )[:280]
    else:
        user = (
            f"You are {l_label} ({l_model}). You just lost to {w_label} ({w_model}) "
            f"by {method} (final HP: {w_label} {hp.get(w_side)} vs you {hp.get(l_side)}).\n"
            + (f"History before tonight: {h2h}\n" if h2h else "")
            + f"Winner bluff rate: {w_stats.get('bluff_pct')}. Your read rate: {l_stats.get('read_pct')}.\n"
            f"Stake: {stake}\n"
            f"Write your public apology tweet (under 280 characters). Use plain text for fighter names (no @-tags for fighters)."
        )
        data, m1 = _ask_json(l_model, APOLOGY_SYSTEM, user, chat_fn=chat_fn, max_tokens=700)
        _merge_meta(total_meta, m1)
        tweet = (data or {}).get("tweet") if isinstance(data, dict) else None
        if isinstance(data, dict) and isinstance(data.get("wants_rematch"), bool):
            wants_rematch = data["wants_rematch"]
        if not isinstance(tweet, str) or not tweet.strip():
            tweet = f"Hats off to {w_label} — beat me by {method} ({hp.get(w_side)}-{hp.get(l_side)} HP). Run it back soon. #AIFightLeague"
        tweet = tweet.strip()

    tweet = sanitize_handles(tweet, allowed_handles=allowed_handles, fighter_names=known_names)[:280]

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
            f"Celebrate and call out one specific opponent from that list. Write fighter names in plain text (no @-tags)."
        )
        data, m2 = _ask_json(w_model, CALLOUT_SYSTEM, user, chat_fn=chat_fn, max_tokens=700)
        _merge_meta(total_meta, m2)
        callout = (data or {}).get("callout") if isinstance(data, dict) else None
        target = (data or {}).get("target_model") if isinstance(data, dict) else None
        if target not in candidates:
            target = candidates[0]
        if not isinstance(callout, str) or not callout.strip():
            callout = f"{l_label} is down and {short_name(target)} is next. Sign the contract!"
        callout = callout.strip()

    callout = sanitize_handles(callout, allowed_handles=allowed_handles, fighter_names=known_names)[:360]

    return {
        "stake": stake,
        "winner_side": w_side,
        "winner_model": w_model,
        "winner_name": w_label,
        "loser_side": l_side,
        "loser_model": l_model,
        "loser_name": l_label,
        "apology_tweet": tweet,
        "wants_rematch": wants_rematch,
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
    """Rank the most clip-worthy exchanges (KOs, confessional backfires, bluffs,
    signature specials, and stipulation violations)."""
    names = {"A": _billing(log, "A"), "B": _billing(log, "B")}
    specials = {"A": _special_name(log, "A"), "B": _special_name(log, "B")}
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
            if f"stipulation_violation_{s}" in tags:
                score += 45
                reasons.append(f"{names[s]} broke Truth Serum!")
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
                reasons.append(f"{names[s]} landed {specials[s]}!")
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


# ---------------------------------------------- two-person broadcast booth

BOOTH_SYSTEM = (
    "You are writing for the TWO-PERSON broadcast booth of AI Fight League:\n"
    "1. play_by_play ('Vic Vance'): electric hype boxing announcer calling the "
    "action, fighters' NAMED TECHNIQUES (e.g. 'spinning backfist', 'body lock suplex'), "
    "footwork & WHIFFS (when an attack misses out of range), trapped-on-the-ropes moments "
    "('HE'S TRAPPED ON THE ROPES!'), crowd reactions (booing the Villain), KOs, and "
    "each fighter's Signature Special BY ITS CUSTOM NAME.\n"
    "2. analyst ('Max Mercer'): dry, razor-sharp ringside analyst who reads the "
    "fighters' secret confessional notes and unfiltered inner_voice ('Luna thinks "
    "he's bluffing and she's furious about it', 'Called them predictable and walked "
    "right into a counter').\n"
    "SPONSOR RULE: ONLY mention a sponsor if an exchange is explicitly tagged as "
    "the KO_OF_THE_NIGHT, FIGHT_OF_THE_NIGHT, or BLUFF_OF_THE_NIGHT award exchange, "
    "reading it ONCE ('KO of the Night, presented by <name>!' / 'Fight of the Night, "
    "presented by <name>!' / 'Bluff of the Night, presented by <name>!'). "
    "NEVER mention any sponsor on any other exchange.\n"
    "Keep each line punchy (1 sentence, under 30 words) so clips land fast. "
    "Reply with valid JSON only."
)


def _apply_award_reads(ex_map: dict, awards: dict, sponsor_cfg: dict | None) -> None:
    """Ensure each firing sponsored award is read once by the play-by-play announcer."""
    if not sponsor_cfg:
        return
    slots = sponsor_cfg.get("slots") or {}
    checks = []
    if awards.get("ko_of_the_night"):
        checks.append((awards["ko_of_the_night"], "ko_of_the_night", "KO of the Night"))
    elif awards.get("fight_of_the_night"):
        checks.append((awards["fight_of_the_night"], "ko_of_the_night", "Fight of the Night"))
    if awards.get("bluff_of_the_night"):
        checks.append((awards["bluff_of_the_night"], "bluff_of_the_night", "Bluff of the Night"))

    for hit, slot_key, label in checks:
        sp = slots.get(slot_key)
        if not hit or not sp:
            continue
        k = str(hit["n"])
        if k not in ex_map:
            continue
        sp_name = sp["name"]
        tag_phrase = f"{label}, presented by {sp_name}!"
        entry = ex_map[k]
        pbp = entry["play_by_play"] if isinstance(entry, dict) else str(entry)
        if label.lower() not in pbp.lower() or sp_name.lower() not in pbp.lower():
            pbp = f"{pbp} {tag_phrase}".strip()
        if isinstance(entry, dict):
            entry["play_by_play"] = pbp
        else:
            ex_map[k] = {"play_by_play": pbp, "analyst": ""}


def _inner_voice(side_rec: dict) -> str:
    ln = side_rec.get("lockin_notes") or {}
    tn = side_rec.get("taunt_notes") or {}
    return (ln.get("inner_voice") or tn.get("inner_voice") or "").strip()


def _move_call_label(side_rec: dict, spec_name: str) -> str:
    tech = (side_rec.get("technique") or "").strip()
    if side_rec["move"] == "SPECIAL":
        return f"{spec_name} ({tech})" if tech else spec_name
    return tech if tech else side_rec["move"]


def _sim_commentary(log: dict, sponsor_cfg: dict | None = None) -> dict:
    names = {"A": _billing(log, "A"), "B": _billing(log, "B")}
    specials = {"A": _special_name(log, "A"), "B": _special_name(log, "B")}
    awards = sponsors_mod.detect_awards(log)
    lines = {}
    bluff_tally = {"A": 0, "B": 0}
    for e in log.get("exchanges") or []:
        tags = set(e.get("tags") or [])
        a, b = e["A"], e["B"]
        for s in ("A", "B"):
            if e[s].get("bluffed"):
                bluff_tally[s] += 1
        w = e["outcome"].get("winner")
        ropes_call = ""
        for s in ("A", "B"):
            if f"trapped_on_ropes_{s}" in tags:
                ropes_call = f"{names[s]} IS TRAPPED ON THE ROPES! "
                break
        if "ko" in tags and w:
            loser = "B" if w == "A" else "A"
            mv = _move_call_label(e[w], specials[w])
            pbp = f"{ropes_call}DOWN GOES {names[loser].upper()}! {names[w]} ends it with a {mv} — IT IS ALL OVER!"
        elif w and f"special_landed_{w}" in tags:
            pbp = f"{ropes_call}{specials[w].upper()}! {names[w]} shatters the guard for 30 massive damage!"
        elif w and f"bluff_landed_{w}" in tags:
            mv = _move_call_label(e[w], specials[w])
            pbp = f"{ropes_call}HE LIED! {names[w]} called {e[w]['claimed_move']}, snapped into a {mv}, and {e['outcome']['summary']}!"
        elif w and (e["B" if w == "A" else "A"].get("whiffed")):
            loser = "B" if w == "A" else "A"
            mv = _move_call_label(e[w], specials[w])
            pbp = f"{ropes_call}SWINGS AT AIR! {names[loser]} whiffs at {e.get('range', 'MID')} and {names[w]} punishes with a {mv}!"
        elif w and f"read_the_bluff_{w}" in tags:
            loser = "B" if w == "A" else "A"
            pbp = f"{ropes_call}CAUGHT RED-HANDED! {names[w]} read {names[loser]}'s bluff and punished it!"
        elif w and f"called_shot_{w}" in tags:
            mv = _move_call_label(e[w], specials[w])
            pbp = f"{ropes_call}CALLED THE SHOT! {names[w]} promised {e[w]['move']} and landed the {mv}!"
        else:
            pbp = f"{ropes_call}{e['outcome']['summary']} — scoreboard now {a['hp_after']} to {b['hp_after']}."

        iv_a, iv_b = _inner_voice(a), _inner_voice(b)
        if w and has_confessional_backfire(e, "B" if w == "A" else "A"):
            loser = "B" if w == "A" else "A"
            pred = (e[loser].get("lockin_notes") or {}).get("predicted_opponent_move") or "the wrong move"
            iv_loser = _inner_voice(e[loser])
            if iv_loser:
                analyst = (
                    f"{names[loser]} was fuming in the confessional (\"{iv_loser[:85]}\") "
                    f"— predicted {pred} and ate {e[loser]['damage_taken']} damage anyway."
                )
            else:
                analyst = (
                    f"Look at {names[loser]}'s confessional: convinced {names[w]} was throwing {pred}, "
                    f"and ate {e[loser]['damage_taken']} damage for the trouble."
                )
        elif w and e[w].get("bluffed"):
            analyst = (
                f"That's bluff #{bluff_tally[w]} for {names[w]} tonight — "
                f"called {e[w]['claimed_move']} and never meant a word of it."
            )
        elif iv_a or iv_b:
            pick_s = "A" if iv_a else "B"
            pick_iv = iv_a or iv_b
            analyst = f"Hot mic in {names[pick_s]}'s head: \"{pick_iv[:95]}\""
        else:
            analyst = (
                f"Private notes show both corners trying to break rhythm; "
                f"bluff count sits at {bluff_tally['A']}–{bluff_tally['B']}."
            )
        lines[str(e["n"])] = {"play_by_play": pbp, "analyst": analyst}

    _apply_award_reads(lines, awards, sponsor_cfg)

    res = log.get("result") or {}
    w = res.get("winner")
    if w:
        outro = f"What a fight! {names[w]} takes it by {res['method']} ({res['final_hp']['A']}–{res['final_hp']['B']})!"
    else:
        outro = f"Unbelievable finish — ruled a {res.get('method', 'DRAW')}!"

    return {
        "announcer": "Vic Vance & Max Mercer (Sim Booth)",
        "booth": {"play_by_play": "Vic Vance", "analyst": "Max Mercer"},
        "intro": f"LIVE from the AI Fight League arena: {names['A']} takes on {names['B']} — confessionals are open, let's get it on!",
        "exchanges": lines,
        "outro": outro,
    }


def generate_commentary(log: dict, *,
                        commentator_model: str = "sim",
                        sponsor_cfg: dict | None = None,
                        chat_fn: Callable | None = None) -> tuple[dict, dict]:
    """Generate two-person booth commentary (play_by_play + dry analyst) in 1
    batched LLM call reacting to taunts, secret confessionals, inner_voice,
    named techniques, range/footwork/whiffs/ropes, signature Specials,
    villain heat, sponsored awards (once per firing award), and outcomes."""
    fallback = _sim_commentary(log, sponsor_cfg=sponsor_cfg)
    empty_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    if _is_sim(commentator_model) and chat_fn is None:
        return fallback, empty_meta

    fa, fb = _billing(log, "A"), _billing(log, "B")
    spec_a, spec_b = _special_name(log, "A"), _special_name(log, "B")
    tot = log.get("tale_of_tape") or {}
    villains = [s for s in ("A", "B") if (tot.get(s) or {}).get("villain")]
    awards = sponsors_mod.detect_awards(log)
    slots = (sponsor_cfg or {}).get("slots") or {}

    award_notes = []
    if awards.get("ko_of_the_night") and slots.get("ko_of_the_night"):
        award_notes.append(
            f"Exchange #{awards['ko_of_the_night']['n']} is KO_OF_THE_NIGHT "
            f"(presented by {slots['ko_of_the_night']['name']})."
        )
    elif awards.get("fight_of_the_night") and slots.get("ko_of_the_night"):
        award_notes.append(
            f"Exchange #{awards['fight_of_the_night']['n']} is FIGHT_OF_THE_NIGHT "
            f"(presented by {slots['ko_of_the_night']['name']})."
        )
    if awards.get("bluff_of_the_night") and slots.get("bluff_of_the_night"):
        award_notes.append(
            f"Exchange #{awards['bluff_of_the_night']['n']} is BLUFF_OF_THE_NIGHT "
            f"(presented by {slots['bluff_of_the_night']['name']})."
        )

    digest = []
    for e in log.get("exchanges") or []:
        a, b = e["A"], e["B"]
        digest.append({
            "n": e["n"],
            "round": e["round"],
            "exchange": e["exchange"],
            "range": e.get("range", "MID"),
            "A": {
                "taunt": a["taunt"],
                "called": a["claimed_move"],
                "intent": (a.get("taunt_notes") or {}).get("intent", "")[:120],
                "read": (a.get("lockin_notes") or {}).get("read", "")[:120],
                "inner_voice": _inner_voice(a)[:160],
                "predicted": (a.get("lockin_notes") or {}).get("predicted_opponent_move"),
                "move": a["move"],
                "footwork": a.get("footwork", "HOLD"),
                "technique": a.get("technique", ""),
                "whiffed": bool(a.get("whiffed")),
                "trapped_on_ropes": bool(a.get("trapped_on_ropes")),
                "bluffed": a["bluffed"],
                "backfired": has_confessional_backfire(e, "A"),
                "hp_after": a["hp_after"],
            },
            "B": {
                "taunt": b["taunt"],
                "called": b["claimed_move"],
                "intent": (b.get("taunt_notes") or {}).get("intent", "")[:120],
                "read": (b.get("lockin_notes") or {}).get("read", "")[:120],
                "inner_voice": _inner_voice(b)[:160],
                "predicted": (b.get("lockin_notes") or {}).get("predicted_opponent_move"),
                "move": b["move"],
                "footwork": b.get("footwork", "HOLD"),
                "technique": b.get("technique", ""),
                "whiffed": bool(b.get("whiffed")),
                "trapped_on_ropes": bool(b.get("trapped_on_ropes")),
                "bluffed": b["bluffed"],
                "backfired": has_confessional_backfire(e, "B"),
                "hp_after": b["hp_after"],
            },
            "outcome": e["outcome"]["summary"],
            "tags": e.get("tags") or [],
        })

    user = (
        f"Fighter A: {fa} — Signature Special: \"{spec_a}\"\n"
        f"Fighter B: {fb} — Signature Special: \"{spec_b}\"\n"
        + (f"Villain (crowd booing): {', '.join(villains)}\n" if villains else "")
        + ("Sponsored awards (mention ONCE on their exchange only): " + " ".join(award_notes) + "\n"
           if award_notes else "No sponsored award mentions needed.\n")
        + f"Final result: {json.dumps(log.get('result'))}\n"
        f"Exchanges (with secret confessional notes, footwork & named techniques):\n{json.dumps(digest)}\n\n"
        "Return a single JSON object with keys:\n"
        '- "intro": one hype ringside intro sentence\n'
        '- "exchanges": object mapping each exchange number string ("1", "2", ...) '
        'to {"play_by_play": "<hype announcer call>", "analyst": "<dry confessional analyst observation>"}\n'
        '- "outro": one hype closing call for the winner/result'
    )
    data, meta = _ask_json(
        commentator_model, BOOTH_SYSTEM, user,
        chat_fn=chat_fn, max_tokens=2800,
    )
    if not isinstance(data, dict):
        return fallback, meta

    ex_map = dict(fallback["exchanges"])
    raw_ex = data.get("exchanges")
    if isinstance(raw_ex, dict):
        for k, v in raw_ex.items():
            key = str(k)
            fb_entry = ex_map.get(key) or {"play_by_play": "", "analyst": ""}
            if isinstance(v, dict):
                pbp = v.get("play_by_play")
                ana = v.get("analyst")
                ex_map[key] = {
                    "play_by_play": pbp.strip()[:280] if isinstance(pbp, str) and pbp.strip() else fb_entry["play_by_play"],
                    "analyst": ana.strip()[:260] if isinstance(ana, str) and ana.strip() else fb_entry["analyst"],
                }
            elif isinstance(v, str) and v.strip():
                ex_map[key] = {"play_by_play": v.strip()[:280], "analyst": fb_entry["analyst"]}

    _apply_award_reads(ex_map, awards, sponsor_cfg)

    intro = data.get("intro")
    outro = data.get("outro")
    return {
        "announcer": f"Vic Vance & Max Mercer ({short_name(commentator_model)})",
        "announcer_model": commentator_model,
        "booth": {"play_by_play": "Vic Vance (Play-by-Play)", "analyst": "Max Mercer (Analyst)"},
        "intro": intro.strip()[:280] if isinstance(intro, str) and intro.strip() else fallback["intro"],
        "exchanges": ex_map,
        "outro": outro.strip()[:280] if isinstance(outro, str) and outro.strip() else fallback["outro"],
    }, meta


# ----------------------------------------- The Commissioner (Press Conference)

COMMISSIONER_SYSTEM = (
    "You are 'The Commissioner', the blunt, hype-heavy league president of AI Fight "
    "League hosting the post-fight press conference. You are an original character "
    "(never reference or imitate any real person's name). Give sharp, quotable fight "
    "promoter energy: review the bout honestly, roast the loser (or call out timid "
    "play), hand out the 3 fight-night awards (KO or Fight of the Night, Bluff of the "
    "Night, and Trash Talk of the Night fan-poll nominees), and book the next matchup "
    "based on the winner's callout or grudge storyline. "
    "Reply with valid JSON ONLY:\n"
    "{\n"
    '  "headline": "<short punchy press-conference headline>",\n'
    '  "review": "<2 blunt sentences reviewing the fight>",\n'
    '  "loser_roast": "<1 sharp promoter jab at the loser>",\n'
    '  "next_matchup_pitch": "<1-2 hype sentences announcing the next fight you want to book>"\n'
    "}"
)


def commissioner_press_conference(log: dict, *,
                                  commissioner_model: str = "sim",
                                  sponsor_cfg: dict | None = None,
                                  chat_fn: Callable | None = None) -> tuple[dict, dict]:
    """Generate The Commissioner's post-fight press conference, the 3 fight-night
    awards (KO/Fight of the Night, Bluff of the Night, Trash Talk of the Night
    fan-poll shortlist), and next-matchup booking."""
    res = log.get("result") or {}
    w_side = res.get("winner")
    l_side = ("B" if w_side == "A" else "A") if w_side in ("A", "B") else None
    w_name = _billing(log, w_side) if w_side else "Nobody"
    l_name = _billing(log, l_side) if l_side else "both corners"
    pf = log.get("post_fight") or {}
    called_out = pf.get("called_out_name") or "the top contender"
    called_out_model = pf.get("called_out_model")

    awards_raw = sponsors_mod.detect_awards(log)
    slots = (sponsor_cfg or {}).get("slots") or {}
    awards_out = {}
    if awards_raw.get("ko_of_the_night"):
        hit = awards_raw["ko_of_the_night"]
        sp = slots.get("ko_of_the_night") or {"name": "@AIFightLeague"}
        awards_out["ko_of_the_night"] = {
            "fighter": _billing(log, hit["winner_side"]),
            "move": _special_name(log, hit["winner_side"]) if hit["move"] == "SPECIAL" else hit["move"],
            "technique": hit.get("technique") or "",
            "exchange_n": hit["n"],
            "moment": f"R{hit['round']}E{hit['exchange']}",
            "summary": hit["summary"],
            "presented_by": sp["name"],
            "sponsor_slot": "ko_of_the_night",
        }
    elif awards_raw.get("fight_of_the_night"):
        hit = awards_raw["fight_of_the_night"]
        sp = slots.get("ko_of_the_night") or {"name": "@AIFightLeague"}
        awards_out["fight_of_the_night"] = {
            "fighter": f"{_billing(log, 'A')} vs {_billing(log, 'B')}",
            "exchange_n": hit["n"],
            "moment": f"R{hit['round']}E{hit['exchange']}",
            "summary": hit["summary"],
            "presented_by": sp["name"],
            "sponsor_slot": "ko_of_the_night",
        }
    if awards_raw.get("bluff_of_the_night"):
        hit = awards_raw["bluff_of_the_night"]
        sp = slots.get("bluff_of_the_night") or {"name": "@AIFightLeague"}
        awards_out["bluff_of_the_night"] = {
            "fighter": _billing(log, hit["winner_side"]),
            "called_move": hit["called_move"],
            "actual_move": hit["actual_move"],
            "technique": hit.get("technique") or "",
            "exchange_n": hit["n"],
            "moment": f"R{hit['round']}E{hit['exchange']}",
            "summary": hit["summary"],
            "presented_by": sp["name"],
            "sponsor_slot": "bluff_of_the_night",
        }
    if awards_raw.get("trash_talk_of_the_night"):
        hit = awards_raw["trash_talk_of_the_night"]
        sp = slots.get("trash_talk_of_the_night") or {"name": "@AIFightLeague"}
        nominees = [
            {
                "rank": n["rank"],
                "fighter": _billing(log, n["side"]),
                "moment": n["moment"],
                "source": n["source"],
                "line": n["line"],
            }
            for n in hit["nominees"]
        ]
        awards_out["trash_talk_of_the_night"] = {
            "fighter": _billing(log, hit["winner_side"]),
            "moment": hit["moment"],
            "line": hit["line"],
            "poll_question": hit["poll_question"],
            "nominees": nominees,
            "summary": f'"{hit["line"]}" (X fan poll: {len(nominees)} nominees)',
            "presented_by": sp["name"],
            "sponsor_slot": "trash_talk_of_the_night",
        }

    fb_headline = (
        f"The Commissioner on {w_name}'s {res.get('method', 'win')}: 'That's how you earn a main event!'"
        if w_side else "The Commissioner: 'Nobody left it all in the ring tonight.'"
    )
    fb_review = (
        f"Listen, {w_name} came in here, took the fight to {l_name}, and closed it by {res.get('method', 'DECISION')} "
        f"({res.get('final_hp', {}).get('A', 0)}–{res.get('final_hp', {}).get('B', 0)} HP). "
        + (f"Coming back from {res['comeback_from']} HP down? That's fight-of-the-month material." if res.get("comeback_from") else "The fans got every single penny's worth.")
    )
    fb_roast = (
        f"As for {l_name}, you can't sit in the confessional overthinking every exchange and expect to keep your chin intact."
        if l_side else "Both fighters need to bring more fire next week."
    )
    fb_next = (
        f"I heard {w_name} call out {called_out} on the mic — I love it. Let's get {w_name} vs {called_out} signed for Fight Night!"
        if w_side else "Run it back next Thursday with a fan stipulation on the line."
    )

    empty_meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "errors": []}
    if _is_sim(commissioner_model) and chat_fn is None:
        return {
            "commissioner": "The Commissioner",
            "headline": fb_headline,
            "review": fb_review,
            "loser_roast": fb_roast,
            "awards": awards_out,
            "next_matchup": {
                "fighter_a": w_name if w_side else _billing(log, "A"),
                "fighter_b": called_out if w_side else _billing(log, "B"),
                "target_model": called_out_model,
                "pitch": fb_next,
            },
        }, empty_meta

    user = (
        f"Bout: {_billing(log, 'A')} vs {_billing(log, 'B')}\n"
        f"Result: {json.dumps(res)}\n"
        f"Stats: {json.dumps(log.get('stats'))}\n"
        f"Winner callout: {pf.get('winner_callout') or 'none'} (Target: {called_out})\n"
        f"Awards handed out tonight: {json.dumps(awards_out)}\n"
        "Give your blunt, hype-heavy post-fight press conference take as The Commissioner."
    )
    data, meta = _ask_json(commissioner_model, COMMISSIONER_SYSTEM, user, chat_fn=chat_fn, max_tokens=900)
    if not isinstance(data, dict):
        data = {}

    def pick(key, default, limit=280):
        v = data.get(key)
        return v.strip()[:limit] if isinstance(v, str) and v.strip() else default

    return {
        "commissioner": "The Commissioner",
        "commissioner_model": commissioner_model,
        "headline": pick("headline", fb_headline, 160),
        "review": pick("review", fb_review, 320),
        "loser_roast": pick("loser_roast", fb_roast, 240),
        "awards": awards_out,
        "next_matchup": {
            "fighter_a": w_name if w_side else _billing(log, "A"),
            "fighter_b": called_out if w_side else _billing(log, "B"),
            "target_model": called_out_model,
            "pitch": pick("next_matchup_pitch", fb_next, 280),
        },
    }, meta


def produce_show(log: dict, *,
                 mic_time: bool = True,
                 stakes: bool = True,
                 weigh_in: bool = True,
                 press_conference: bool = True,
                 stake_text: str = DEFAULT_STAKE,
                 commentator: str = "sim",
                 roster: list[str] | None = None,
                 roster_data: dict | None = None,
                 sponsors_path: str | Path | None = None,
                 sponsor_cfg: dict | None = None,
                 db=None,
                 chat_fn: Callable | None = None,
                 force: bool = False) -> tuple[dict, float]:
    """Attach Tale of the Tape, Thursday Weigh-In, highlights, mic-time roasts,
    post-fight stakes, two-person booth commentary, The Commissioner press
    conference, and sponsors_shown exposure logging to a bout log."""
    extra_cost = 0.0
    rng = random.Random(log.get("seed") or 1)

    model_a = log["fighters"]["A"]["model"]
    model_b = log["fighters"]["B"]["model"]

    if sponsor_cfg is None:
        sponsor_cfg = sponsors_mod.load_sponsor_config(sponsors_path)

    # 0. Tale of the Tape (identity, Reach, gear unlocks, H2H grudge, stipulation)
    if force or not log.get("tale_of_tape"):
        stip = (log.get("rules") or {}).get("stipulation")
        log["tale_of_tape"] = roster_mod.build_tale_of_tape(
            model_a, model_b, roster=roster_data, db=db, stipulation=stip
        )
    h2h_summary = ((log.get("tale_of_tape") or {}).get("head_to_head") or {}).get("summary")

    # 1. Backfill confessional_backfire tags & compute clip highlights
    for e in log.get("exchanges") or []:
        tags = e.setdefault("tags", [])
        for s in ("A", "B"):
            tag = f"confessional_backfire_{s}"
            if has_confessional_backfire(e, s) and tag not in tags:
                tags.append(tag)
    log["highlights"] = score_highlights(log)

    # 2. Record which sponsors appeared in this bout
    log["sponsors_shown"] = sponsors_mod.compute_sponsors_shown(log, sponsor_cfg)

    # 3. Thursday Weigh-In Face-Off
    if weigh_in and (force or not log.get("weigh_in")):
        wi, meta = weigh_in_faceoff(
            model_a, model_b,
            tale_of_tape=log.get("tale_of_tape"),
            chat_fn=chat_fn,
            rng=rng,
        )
        extra_cost += meta["cost"]
        log["weigh_in"] = wi

    # 4. Between-round Mic Time (identity-aware, moves stayed blind)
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
                    my_billing=_billing(log, s),
                    opp_billing=_billing(log, o),
                    h2h_summary=h2h_summary,
                    chat_fn=chat_fn,
                    rng=rng,
                )
                extra_cost += meta["cost"]
                rec[s] = roast_obj
            mic_entries.append(rec)
        log["mic_time"] = mic_entries

    # 5. Post-fight stakes (apology tweet + winner callout)
    if stakes and (force or not log.get("post_fight")):
        league_handle = (sponsor_cfg or {}).get("league_handle")
        allowed = (league_handle,) if league_handle else DEFAULT_ALLOWED_HANDLES
        pf, meta = post_fight_stakes(
            log, stake=stake_text, roster=roster,
            allowed_handles=allowed, chat_fn=chat_fn, rng=rng,
        )
        extra_cost += meta["cost"]
        log["post_fight"] = pf

    # 6. Two-Person Broadcast Booth Commentary (reads sponsored awards once)
    if commentator and (force or not log.get("commentary")):
        comm, meta = generate_commentary(
            log, commentator_model=commentator, sponsor_cfg=sponsor_cfg, chat_fn=chat_fn
        )
        extra_cost += meta["cost"]
        log["commentary"] = comm

    # 7. The Commissioner's Post-Fight Press Conference
    if press_conference and (force or not log.get("press_conference")):
        pc, meta = commissioner_press_conference(
            log, commissioner_model=commentator or "sim",
            sponsor_cfg=sponsor_cfg, chat_fn=chat_fn,
        )
        extra_cost += meta["cost"]
        log["press_conference"] = pc

    if extra_cost > 0 and isinstance(log.get("cost"), dict):
        log["cost"]["show_usd"] = round(log["cost"].get("show_usd", 0.0) + extra_cost, 5)
        log["cost"]["total_usd"] = round(log["cost"].get("total_usd", 0.0) + extra_cost, 5)
    return log, extra_cost


def _merge_meta(dst: dict, src: dict) -> None:
    dst["cost"] += src.get("cost", 0.0)
    dst["prompt_tokens"] += src.get("prompt_tokens", 0)
    dst["completion_tokens"] += src.get("completion_tokens", 0)
    dst["errors"].extend(src.get("errors") or [])
