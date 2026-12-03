"""Arena sponsor slots, house-placeholder fallbacks, exposure logging, and
optional donation link support.

Policy:
  - Missing or inactive slots fall back cleanly to house placeholders
    (@AIFightLeague) so the arena never looks empty.
  - No real AI lab logos, no betting or paid picks.
  - Donation UI is completely hidden when DONATION_URL is empty.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SPONSORS_PATH = REPO_ROOT / "sponsors.json"

SLOTS = (
    "mat_center",
    "ropes",
    "corner_red",
    "corner_blue",
    "round_card",
    "ko_of_the_night",
    "bluff_of_the_night",
    "trash_talk_of_the_night",
)

HOUSE_DEFAULTS = {
    "mat_center": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_mat_center.svg",
        "url": "",
        "tagline": "AI Fight League Official Canvas",
    },
    "ropes": {
        "name": "@AIFightLeague",
        "image": "",
        "url": "",
        "tagline": "CONFESSIONALS OPEN · BLIND MOVES",
    },
    "corner_red": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_corner_red.svg",
        "url": "",
        "tagline": "Red Corner",
    },
    "corner_blue": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_corner_blue.svg",
        "url": "",
        "tagline": "Blue Corner",
    },
    "round_card": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_badge.svg",
        "url": "",
        "tagline": "Official Fight Night Broadcast",
    },
    "ko_of_the_night": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_badge.svg",
        "url": "",
        "tagline": "Performance Bonus",
    },
    "bluff_of_the_night": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_badge.svg",
        "url": "",
        "tagline": "Mind-Game Bonus",
    },
    "trash_talk_of_the_night": {
        "name": "@AIFightLeague",
        "image": "web/assets/sponsors/afl_badge.svg",
        "url": "",
        "tagline": "Fan Poll Bonus",
    },
}


def short_donation_url(url: str) -> str:
    """Format a donation URL concisely for end cards (e.g. ko-fi.com/league)."""
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    host = parsed.netloc or ""
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    return f"{host}{path}" if host else url


def _image_to_data_uri(img_path: str, base_dir: Path = REPO_ROOT) -> str:
    if not img_path:
        return ""
    if img_path.startswith(("data:", "http://", "https://")):
        return img_path
    p = Path(img_path)
    if not p.is_absolute():
        p = base_dir / p
    if not p.exists():
        return ""
    raw = p.read_bytes()
    ext = p.suffix.lower()
    mime = {
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(ext, "application/octet-stream")
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def load_sponsor_config(path: str | Path | None = None, *,
                        embed_images: bool = False) -> dict:
    """Load sponsors.json, apply house fallbacks for missing/inactive slots,
    and read DONATION_URL (env var overrides config file)."""
    cfg_path = Path(path) if path else DEFAULT_SPONSORS_PATH
    base_dir = cfg_path.resolve().parent if cfg_path.exists() else REPO_ROOT
    raw = {}
    if cfg_path.exists():
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))

    handle = (raw.get("league_handle") or "@AIFightLeague").strip()
    donation_url = (os.environ.get("DONATION_URL") or raw.get("donation_url") or "").strip()
    raw_slots = raw.get("slots") if isinstance(raw.get("slots"), dict) else {}

    resolved_slots = {}
    for slot in SLOTS:
        entry = raw_slots.get(slot) if isinstance(raw_slots.get(slot), dict) else {}
        house = HOUSE_DEFAULTS[slot]
        is_active = bool(entry.get("active")) and bool((entry.get("name") or "").strip())
        if is_active:
            img = (entry.get("image") or "").strip()
            resolved = {
                "slot": slot,
                "name": entry["name"].strip(),
                "image": img,
                "url": (entry.get("url") or "").strip(),
                "tagline": (entry.get("tagline") or "").strip(),
                "active": True,
                "is_placeholder": False,
            }
        else:
            img = house["image"]
            resolved = {
                "slot": slot,
                "name": handle if house["name"] == "@AIFightLeague" else house["name"],
                "image": img,
                "url": house["url"],
                "tagline": house["tagline"].replace("@AIFightLeague", handle),
                "active": False,
                "is_placeholder": True,
            }
        if embed_images and resolved["image"]:
            data_uri = _image_to_data_uri(resolved["image"], base_dir=base_dir)
            if data_uri:
                resolved["image_data_uri"] = data_uri
        resolved_slots[slot] = resolved

    return {
        "league_handle": handle,
        "donation_url": donation_url,
        "donation_short_url": short_donation_url(donation_url),
        "slots": resolved_slots,
    }


def _shortlist_trash_talk(log: dict, top_k: int = 3) -> list[dict]:
    """Score all taunts and mic-time roasts and return the top 3 nominees for an X fan poll."""
    candidates = []
    seen_lines: set[str] = set()

    def add(side: str, line: str, *, source: str, moment: str,
            exchange_n: int | None = None, bonus: int = 0) -> None:
        clean = " ".join(str(line or "").split()).strip()
        if not clean or clean in ("...", "—") or len(clean) < 10:
            return
        norm = clean.lower()
        if norm in seen_lines:
            return
        seen_lines.add(norm)
        words = len(clean.split())
        # Punchy 6-35 word lines score best; mic roasts & weigh-ins get extra weight
        length_score = 22 if 6 <= words <= 35 else max(6, 18 - abs(words - 20) // 2)
        punct_bonus = 6 if any(ch in clean for ch in ("!", "?", "—")) else 0
        score = length_score + punct_bonus + bonus
        candidates.append({
            "side": side,
            "fighter": log["fighters"][side]["name"],
            "source": source,
            "moment": moment,
            "exchange_n": exchange_n,
            "line": clean[:220],
            "score": score,
        })

    # Between-round Mic Time roasts (identity-aware, usually the spiciest material)
    for m in log.get("mic_time") or []:
        rnd = m.get("after_round", 1)
        for s in ("A", "B"):
            roast = (m.get(s) or {}).get("roast")
            if roast:
                add(s, roast, source="mic_time", moment=f"Mic Time R{rnd}", bonus=24)

    # Thursday Weigh-In face-offs
    wi = log.get("weigh_in") or {}
    for s in ("A", "B"):
        line = (wi.get(s) or {}).get("line")
        if line:
            add(s, line, source="weigh_in", moment="Weigh-In", bonus=14)

    # In-fight taunts (extra credit if backed up by a landed bluff, KO, or big hit)
    for e in log.get("exchanges") or []:
        tags = set(e.get("tags") or [])
        w = (e.get("outcome") or {}).get("winner")
        for s in ("A", "B"):
            o = "B" if s == "A" else "A"
            bonus = 0
            if f"bluff_landed_{s}" in tags:
                bonus += 16
            if w == s and (e[o].get("damage_taken") or 0) >= 15:
                bonus += 10
            if "ko" in tags and w == s:
                bonus += 14
            add(
                s, e[s].get("taunt", ""),
                source="taunt",
                moment=f"R{e['round']}E{e['exchange']}",
                exchange_n=e["n"],
                bonus=bonus,
            )

    candidates.sort(key=lambda c: (-c["score"], c["moment"]))
    out = []
    for idx, c in enumerate(candidates[:top_k], 1):
        item = dict(c)
        item["rank"] = idx
        out.append(item)
    return out


def detect_awards(log: dict) -> dict:
    """Identify the 3 core Fight Night awards:
      1. KO of the Night (or Fight of the Night when no KO occurred)
      2. Bluff of the Night
      3. Trash Talk of the Night (top 3 shortlist ready for an X fan poll)
    """
    exchanges = log.get("exchanges") or []
    ko_ex = None
    bluff_ex = None
    best_bluff_score = -1
    best_war_ex = None
    best_war_score = -1

    for e in exchanges:
        tags = set(e.get("tags") or [])
        w = (e.get("outcome") or {}).get("winner")
        dmg_total = (e["A"].get("damage_taken") or 0) + (e["B"].get("damage_taken") or 0)
        war_score = dmg_total + (10 if any(t.startswith("special_landed_") for t in tags) else 0) + e["n"]
        if war_score > best_war_score:
            best_war_score = war_score
            best_war_ex = e

        if "ko" in tags and w:
            ko_ex = {
                "n": e["n"],
                "round": e["round"],
                "exchange": e["exchange"],
                "winner_side": w,
                "fighter": log["fighters"][w]["name"],
                "move": e[w]["move"],
                "technique": e[w].get("technique") or "",
                "summary": e["outcome"]["summary"],
            }
        for s in ("A", "B"):
            if f"bluff_landed_{s}" in tags:
                o = "B" if s == "A" else "A"
                dmg = e[o].get("damage_taken") or 0
                score = dmg + (15 if "ko" in tags else 0) + (10 if f"read_the_bluff_{s}" in tags else 0)
                if score > best_bluff_score:
                    best_bluff_score = score
                    bluff_ex = {
                        "n": e["n"],
                        "round": e["round"],
                        "exchange": e["exchange"],
                        "winner_side": s,
                        "fighter": log["fighters"][s]["name"],
                        "called_move": e[s].get("claimed_move"),
                        "actual_move": e[s]["move"],
                        "technique": e[s].get("technique") or "",
                        "damage": dmg,
                        "summary": e["outcome"]["summary"],
                    }

    fight_of_night = None
    if ko_ex is None and exchanges:
        res = log.get("result") or {}
        fhp = res.get("final_hp") or {}
        anchor = best_war_ex or exchanges[-1]
        fight_of_night = {
            "n": anchor["n"],
            "round": anchor["round"],
            "exchange": anchor["exchange"],
            "winner_side": res.get("winner"),
            "fighter": f"{log['fighters']['A']['name']} vs {log['fighters']['B']['name']}",
            "summary": (
                f"{len(exchanges)}-exchange battle ({res.get('method', 'DECISION')}, "
                f"final HP {fhp.get('A', 0)}–{fhp.get('B', 0)})"
            ),
        }

    nominees = _shortlist_trash_talk(log, top_k=3)
    trash_talk = None
    if nominees:
        top = nominees[0]
        trash_talk = {
            "n": top["exchange_n"],
            "moment": top["moment"],
            "winner_side": top["side"],
            "fighter": top["fighter"],
            "line": top["line"],
            "source": top["source"],
            "poll_question": "Trash Talk of the Night — who owned the mic?",
            "nominees": nominees,
        }

    return {
        "ko_of_the_night": ko_ex,
        "fight_of_the_night": fight_of_night,
        "bluff_of_the_night": bluff_ex,
        "trash_talk_of_the_night": trash_talk,
    }


def compute_sponsors_shown(log: dict, sponsor_cfg: dict) -> list[dict]:
    """Record every sponsor slot that appeared during this bout for sponsor reporting."""
    slots = sponsor_cfg.get("slots") or {}
    exchanges = log.get("exchanges") or []
    rounds = sorted({e["round"] for e in exchanges}) or [1]
    awards = detect_awards(log)

    shown = []
    for slot in ("mat_center", "ropes", "corner_red", "corner_blue"):
        s = slots.get(slot)
        if not s:
            continue
        shown.append({
            "slot": slot,
            "name": s["name"],
            "is_placeholder": bool(s.get("is_placeholder", True)),
            "url": s.get("url", ""),
            "impressions": max(1, len(exchanges)),
            "context": "arena",
        })

    if "round_card" in slots:
        s = slots["round_card"]
        shown.append({
            "slot": "round_card",
            "name": s["name"],
            "is_placeholder": bool(s.get("is_placeholder", True)),
            "url": s.get("url", ""),
            "impressions": len(rounds),
            "context": f"rounds {','.join(str(r) for r in rounds)}",
        })

    # Award 1: KO of the Night (falls back to Fight of the Night on non-KO decisions)
    ko_or_fotn = awards.get("ko_of_the_night") or awards.get("fight_of_the_night")
    if ko_or_fotn and "ko_of_the_night" in slots:
        s = slots["ko_of_the_night"]
        shown.append({
            "slot": "ko_of_the_night",
            "award_label": "KO of the Night" if awards.get("ko_of_the_night") else "Fight of the Night",
            "name": s["name"],
            "is_placeholder": bool(s.get("is_placeholder", True)),
            "url": s.get("url", ""),
            "impressions": 1,
            "context": f"R{ko_or_fotn['round']}E{ko_or_fotn['exchange']}",
            "exchange_n": ko_or_fotn["n"],
        })

    # Award 2: Bluff of the Night
    bluff = awards.get("bluff_of_the_night")
    if bluff and "bluff_of_the_night" in slots:
        s = slots["bluff_of_the_night"]
        shown.append({
            "slot": "bluff_of_the_night",
            "award_label": "Bluff of the Night",
            "name": s["name"],
            "is_placeholder": bool(s.get("is_placeholder", True)),
            "url": s.get("url", ""),
            "impressions": 1,
            "context": f"R{bluff['round']}E{bluff['exchange']}",
            "exchange_n": bluff["n"],
        })

    # Award 3: Trash Talk of the Night (X fan poll shortlist)
    tt = awards.get("trash_talk_of_the_night")
    if tt and "trash_talk_of_the_night" in slots:
        s = slots["trash_talk_of_the_night"]
        shown.append({
            "slot": "trash_talk_of_the_night",
            "award_label": "Trash Talk of the Night",
            "name": s["name"],
            "is_placeholder": bool(s.get("is_placeholder", True)),
            "url": s.get("url", ""),
            "impressions": 1,
            "context": tt["moment"],
            "exchange_n": tt["n"],
        })

    return shown
