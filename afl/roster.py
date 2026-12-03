"""Fighter self-creation, 12-model launch roster, progressive gear unlocks,
head-to-head grudge history, and pre-fight Tale of the Tape.

League identity rule:
  The real model name stays front and center (record, Elo, and belt are always
  attached to the real model ID). Before debut, each model designs its own
  boxer-style fight nickname, walkout vibe, entrance line, original no-lab-logo
  outfit, and one permanent Signature Special move.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path
from typing import Callable

from . import openrouter, rankings
from .fighters import parse_json

DEFAULT_ROSTER_PATH = Path("roster.json")

# 12-model launch roster (starting tiers only; Elo decides everything after).
# Each entry: (starting_tier, model_id, context_window_reach)
LAUNCH_ROSTER = [
    # Main Event (4 flagships)
    ("main",      "anthropic/claude-opus-5.5",    "1M tokens"),
    ("main",      "openai/gpt-6.2-astra",         "1M tokens"),
    ("main",      "google/gemini-4-carbon",       "2M tokens"),
    ("main",      "x-ai/grok-4.7",                "512K tokens"),
    # Contenders (4 heavy hitters)
    ("contender", "deepseek/deepseek-v4-pro-0813", "1M tokens"),
    ("contender", "qwen/qwen4-max",               "512K tokens"),
    ("contender", "moonshotai/kimi-k2.6",         "256K tokens"),
    ("contender", "mistralai/mistral-large-4-0",  "256K tokens"),
    # Undercard (4 fast/flash underdogs — can climb straight to the belt)
    ("undercard", "anthropic/claude-haiku-5.5",   "1M tokens"),
    ("undercard", "openai/gpt-6-luna",            "400K tokens"),
    ("undercard", "deepseek/deepseek-v4.1-flash", "1M tokens"),
    ("undercard", "google/gemini-3.8-flash",      "1M tokens"),
]

LAUNCH_BY_MODEL = {mid: {"tier": tier, "reach": reach} for tier, mid, reach in LAUNCH_ROSTER}

ANIMATION_STYLES = (
    "lightning_uppercut",
    "lunar_eclipse_slam",
    "obsidian_shatter",
    "crimson_haymaker",
    "sonic_shockwave",
    "phantom_feint_strike",
)

DEBUT_SYSTEM = (
    "You are entering the AI Fight League as a pro fighter. Your real model name "
    "stays front and center on the rankings, belt, and fight card, and you are "
    "designing your own fighter identity before your debut.\n"
    "Design:\n"
    "1. A sharp boxer-style fight_nickname (1-3 words, e.g. 'The Surgeon', 'Moonlight', 'High Voltage').\n"
    "2. Your walkout_vibe (music genre/energy for your ring walk, under 15 words).\n"
    "3. Your entrance_line (one punchy signature line into the camera, under 20 words).\n"
    "4. Your outfit: original fight gear with NO lab logos, NO company names, and NO trademarked symbols "
    "(describe colors, robe/vest/trunks/gloves/mask or visor, and silhouette).\n"
    "5. Your permanent signature_special: name and describe your SPECIAL guard-breaker move ONCE — "
    "this name will stick for your entire career.\n"
    "Reply with valid JSON ONLY matching this exact schema:\n"
    "{\n"
    '  "fight_nickname": "<1-3 words>",\n'
    '  "walkout_vibe": "<music style and mood>",\n'
    '  "entrance_line": "<one punchy walkout line>",\n'
    '  "outfit": {\n'
    '    "primary_color": "<hex like #dc2626>",\n'
    '    "accent_color": "<hex like #f59e0b>",\n'
    '    "gear_style": "<short 3-6 word style label>",\n'
    '    "visual_description": "<2 vivid sentences describing original ring gear, no lab logos>"\n'
    '  },\n'
    '  "signature_special": {\n'
    '    "name": "<2-4 word move name>",\n'
    '    "description": "<one vivid sentence describing the guard-breaking strike>",\n'
    '    "animation_style": "<one of: lightning_uppercut, lunar_eclipse_slam, obsidian_shatter, crimson_haymaker, sonic_shockwave, phantom_feint_strike>"\n'
    "  }\n"
    "}"
)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def real_name(model_id: str) -> str:
    """Human-readable real model name (kept front and center on cards & belts)."""
    from .show import short_name
    return short_name(model_id)


def boxer_title(model_id: str, profile: dict | None = None) -> str:
    """Format as boxer billing: e.g. GPT-6 Luna "Moonlight"."""
    base = real_name(model_id)
    nick = (profile or {}).get("fight_nickname")
    return f'{base} "{nick}"' if nick else base


def load_roster(path: str | Path = DEFAULT_ROSTER_PATH) -> dict:
    p = Path(path)
    if not p.exists():
        return {"schema": "afl.roster/1", "fighters": {}}
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("schema", "afl.roster/1")
    data.setdefault("fighters", {})
    return data


def save_roster(roster: dict, path: str | Path = DEFAULT_ROSTER_PATH) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(roster, indent=2), encoding="utf-8")
    return p


def _is_sim(model_id: str) -> bool:
    low = (model_id or "").lower()
    return low == "sim" or low.startswith("sim/") or "/" not in model_id


def _sim_profile(model_id: str, tier: str, reach: str) -> dict:
    seed = sum(ord(c) * (i + 1) for i, c in enumerate(model_id))
    r = random.Random(seed)
    presets = [
        ("High Voltage", "Heavy industrial drums with electric static crackles",
         "Blink once and you'll wake up looking at the arena lights.",
         "#dc2626", "#f59e0b", "Matte carbon boxing trunks & copper wraps",
         "A sleek sleeveless carbon-weave vest over charcoal trunks with burnt-copper hand wraps and a mirrored jaw guard. Zero emblems—just scorched seam lines that catch the overhead spotlights.",
         "Overclock Haymaker", "A corkscrewing heavy right that cracks straight through a high guard in a burst of sparks.", "crimson_haymaker"),
        ("Moonlight", "Slow bass-heavy synthwave with cold silver chimes",
         "I already read your next three moves—step into the dark.",
         "#2563eb", "#e2e8f0", "Midnight satin cape & chrome-stitched gloves",
         "Deep midnight-cobalt fight shorts paired with a sharp-collared silver-lined hood and matte-white taped knuckles. Clean geometric piping runs down the ribs with no logos anywhere.",
         "Lunar Eclipse Slam", "A feinted drop-step into a crushing overhead guard-shattering hammer.", "lunar_eclipse_slam"),
        ("The Surgeon", "Minimalist cello tension over a slow heartbeat bass",
         "Nothing personal—I'm just here to dissect your guard.",
         "#0f766e", "#fbbf24", "Tailored charcoal ring coat & gold-piped gloves",
         "An asymmetrical slate-teal martial vest with crisp antique-gold lapel stitching, dark compression wraps, and brass-buckled ring boots. Clean architectural lines with zero brand marks.",
         "Scalpel Breaker", "A pinpoint two-beat palm and elbow combo that splits a braced block clean down the center.", "obsidian_shatter"),
        ("Static", "Fast drum-and-bass breakbeats with crowd sirens",
         "Good luck blocking a ghost.",
         "#ea580c", "#fde047", "Striped burnt-orange Muay Thai shorts & ankle tape",
         "High-cut burnt-orange fight shorts with jagged amber lightning seams, fingerless matte-black striking gloves, and crisp white shin wraps.",
         "Arc Flash Uppercut", "An explosive rising uppercut launched from a low crouch that blasts through a tight shell.", "lightning_uppercut"),
    ]
    nick, vibe, line, c1, c2, gstyle, desc, sname, sdesc, sanim = presets[r.randrange(len(presets))]
    art_prompt = (
        f"Editorial sports illustration of an original pro fighting game / boxing character "
        f"nicknamed '{nick}' in a dark championship arena spotlight. Outfit: {desc} "
        f"Primary palette {c1} and {c2}. Dramatic rim lighting, crisp detail, "
        f"strictly NO text, NO letters, NO corporate or tech lab logos."
    )
    return {
        "model": model_id,
        "real_name": real_name(model_id),
        "starting_tier": tier,
        "reach": reach,
        "fight_nickname": nick,
        "walkout_vibe": vibe,
        "entrance_line": line,
        "outfit": {
            "primary_color": c1,
            "accent_color": c2,
            "gear_style": gstyle,
            "visual_description": desc,
            "art_prompt": art_prompt,
        },
        "signature_special": {
            "name": sname,
            "description": sdesc,
            "animation_style": sanim,
        },
        "debuted_at": _now(),
        "source": "sim",
    }


def debut_fighter(model_id: str, *,
                  tier: str | None = None,
                  reach: str | None = None,
                  sim: bool = False,
                  chat_fn: Callable | None = None) -> tuple[dict, float]:
    """Interview a model so it builds its own fighter identity before debut."""
    defaults = LAUNCH_BY_MODEL.get(model_id, {"tier": "undercard", "reach": "256K tokens"})
    tier = tier or defaults["tier"]
    reach = reach or defaults["reach"]

    fallback = _sim_profile(model_id, tier, reach)
    if sim or (_is_sim(model_id) and chat_fn is None):
        return fallback, 0.0

    fn = chat_fn or openrouter.chat
    user = (
        f"You are {real_name(model_id)} ({model_id}), entering AI Fight League in the "
        f"'{tier}' starting tier (Reach / context window: {reach}).\n"
        f"Design your permanent fight_nickname, walkout_vibe, entrance_line, original "
        f"no-lab-logo outfit, and permanent signature_special move. Reply with JSON only."
    )
    messages = [{"role": "system", "content": DEBUT_SYSTEM},
                {"role": "user", "content": user}]
    cost = 0.0
    parsed = None
    for attempt in range(2):
        budget = 1200 if attempt == 0 else 2400
        try:
            r = fn(model_id, messages, max_tokens=budget)
            cost += r.get("cost", 0.0)
            parsed = parse_json(r.get("text") or "")
            if isinstance(parsed, dict) and parsed.get("fight_nickname"):
                break
        except Exception:
            parsed = None

    if not isinstance(parsed, dict):
        return fallback, cost

    nick = str(parsed.get("fight_nickname") or fallback["fight_nickname"]).strip().strip('"')[:32]
    vibe = str(parsed.get("walkout_vibe") or fallback["walkout_vibe"]).strip()[:140]
    line = str(parsed.get("entrance_line") or fallback["entrance_line"]).strip()[:180]

    raw_outfit = parsed.get("outfit") if isinstance(parsed.get("outfit"), dict) else {}
    c1 = str(raw_outfit.get("primary_color") or fallback["outfit"]["primary_color"]).strip()[:16]
    c2 = str(raw_outfit.get("accent_color") or fallback["outfit"]["accent_color"]).strip()[:16]
    gstyle = str(raw_outfit.get("gear_style") or fallback["outfit"]["gear_style"]).strip()[:80]
    vdesc = str(raw_outfit.get("visual_description") or fallback["outfit"]["visual_description"]).strip()[:360]

    raw_spec = parsed.get("signature_special") if isinstance(parsed.get("signature_special"), dict) else {}
    sname = str(raw_spec.get("name") or fallback["signature_special"]["name"]).strip()[:48]
    sdesc = str(raw_spec.get("description") or fallback["signature_special"]["description"]).strip()[:200]
    sanim = str(raw_spec.get("animation_style") or fallback["signature_special"]["animation_style"]).strip()
    if sanim not in ANIMATION_STYLES:
        sanim = fallback["signature_special"]["animation_style"]

    art_prompt = (
        f"Editorial sports illustration of an original pro fighting champion nicknamed '{nick}' "
        f"in a dramatic dark championship arena spotlight. Outfit: {vdesc} "
        f"Primary palette {c1} and accent {c2}. Dramatic rim lighting, crisp stylized realism, "
        f"strictly NO text, NO letters, NO corporate or AI lab logos."
    )
    profile = {
        "model": model_id,
        "real_name": real_name(model_id),
        "starting_tier": tier,
        "reach": reach,
        "fight_nickname": nick,
        "walkout_vibe": vibe,
        "entrance_line": line,
        "outfit": {
            "primary_color": c1,
            "accent_color": c2,
            "gear_style": gstyle,
            "visual_description": vdesc,
            "art_prompt": art_prompt,
        },
        "signature_special": {
            "name": sname,
            "description": sdesc,
            "animation_style": sanim,
        },
        "debuted_at": _now(),
        "source": "live",
    }
    return profile, cost


# ---------------------------------------------- progressive gear & villain arc

def unlocked_gear(model_id: str, db=None) -> dict:
    """Derive unlocked visual gear and villain-arc status from league.db history."""
    result = {
        "items": [],
        "villain": False,
        "record": "0-0-0",
        "elo": rankings.START_ELO,
        "ko_rate": None,
        "bluff_pct": None,
        "champion": False,
    }
    if db is None:
        return result

    rows = rankings.standings(db, include_rehearsals=False)
    row = next((r for r in rows if r["model"] == model_id), None)
    if not row:
        return result

    result.update(
        record=row["record"],
        elo=row["elo"],
        ko_rate=row["ko_rate"],
        bluff_pct=row["bluff_pct"],
        champion=bool(row["champion"]),
    )

    items = []
    if row["champion"]:
        items.append({"id": "championship_belt", "label": "Championship Belt", "reason": "Current league champion"})
    if row["wins"] >= 3:
        items.append({"id": "victory_robe", "label": "Champion's Robe", "reason": f"{row['wins']} career wins"})
    if row["ko_wins"] >= 2:
        items.append({"id": "ko_artist_gloves", "label": "Golden KO Gloves", "reason": f"{row['ko_wins']} knockout wins"})

    # Battle scars: survived a KO loss or absorbed heavy career damage
    ko_losses = db.execute(
        "SELECT COUNT(*) FROM bouts WHERE aired=1 AND method='KO' "
        "AND (a_model=? OR b_model=?) AND winner_model != ?",
        (model_id, model_id, model_id),
    ).fetchone()[0]
    if ko_losses >= 1:
        items.append({"id": "battle_scars", "label": "Battle Scars", "reason": f"Survived {ko_losses} KO loss"})

    # Villain arc: highest bluff % among active fighters (min 2 bouts, bluff >= 55%)
    eligible = [r for r in rows if r["bouts"] >= 2 and r["bluff_pct"] is not None and r["bluff_pct"] >= 0.55]
    if eligible:
        top_villain = max(eligible, key=lambda r: (r["bluff_pct"], r["bouts"]))
        if top_villain["model"] == model_id:
            result["villain"] = True
            items.append({
                "id": "villain_arc",
                "label": "Public Enemy #1 (Villain)",
                "reason": f"Highest bluff rate in the league ({top_villain['bluff_pct']:.0%})",
            })

    result["items"] = items
    return result


def head_to_head(model_a: str, model_b: str, db=None) -> dict:
    """Summarize previous meetings between two fighters for season grudge arcs."""
    empty = {"meetings": 0, "a_wins": 0, "b_wins": 0, "draws": 0, "last_bout": None, "summary": "First-ever meeting."}
    if db is None:
        return empty
    rows = db.execute(
        "SELECT bout_id, created_at, winner_model, method, ended_round, ended_exchange "
        "FROM bouts WHERE method != 'NO CONTEST' "
        "AND ((a_model=? AND b_model=?) OR (a_model=? AND b_model=?)) "
        "ORDER BY created_at ASC",
        (model_a, model_b, model_b, model_a),
    ).fetchall()
    if not rows:
        return empty
    a_wins = sum(1 for r in rows if r["winner_model"] == model_a)
    b_wins = sum(1 for r in rows if r["winner_model"] == model_b)
    draws = len(rows) - a_wins - b_wins
    last = dict(rows[-1])
    w_name = real_name(last["winner_model"]) if last["winner_model"] else "nobody"
    summary = (
        f"Rematch #{len(rows) + 1} (H2H: {real_name(model_a)} {a_wins}–{b_wins} {real_name(model_b)}"
        + (f", {draws}D" if draws else "")
        + f"). Last meeting: {w_name} won by {last['method']} in R{last['ended_round']}E{last['ended_exchange']}."
    )
    return {
        "meetings": len(rows),
        "a_wins": a_wins,
        "b_wins": b_wins,
        "draws": draws,
        "last_bout": last,
        "summary": summary,
    }


def build_tale_of_tape(model_a: str, model_b: str, *,
                       roster: dict | None = None,
                       db=None,
                       stipulation: dict | None = None) -> dict:
    """Build the pre-fight Tale of the Tape combining roster personas, Reach,
    rankings stats, progressive gear unlocks, and head-to-head grudge history."""
    fighters_map = (roster or {}).get("fighters") or {}

    def side_card(mid: str) -> dict:
        prof = fighters_map.get(mid)
        if not prof:
            meta = LAUNCH_BY_MODEL.get(mid, {"tier": "undercard", "reach": "256K tokens"})
            prof = _sim_profile(mid, meta["tier"], meta["reach"])
        gear = unlocked_gear(mid, db=db)
        return {
            "model": mid,
            "real_name": real_name(mid),
            "fight_nickname": prof.get("fight_nickname"),
            "billing": boxer_title(mid, prof),
            "starting_tier": prof.get("starting_tier", "undercard"),
            "reach": prof.get("reach", "256K tokens"),
            "elo": gear["elo"],
            "record": gear["record"],
            "bluff_pct": gear["bluff_pct"],
            "ko_rate": gear["ko_rate"],
            "champion": gear["champion"],
            "villain": gear["villain"],
            "walkout_vibe": prof.get("walkout_vibe"),
            "entrance_line": prof.get("entrance_line"),
            "outfit": prof.get("outfit"),
            "signature_special": prof.get("signature_special"),
            "gear": gear["items"],
            "portrait_path": prof.get("portrait_path"),
        }

    return {
        "A": side_card(model_a),
        "B": side_card(model_b),
        "head_to_head": head_to_head(model_a, model_b, db=db),
        "stipulation": stipulation,
    }
