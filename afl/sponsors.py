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


def detect_awards(log: dict) -> dict:
    """Identify the KO of the Night and Bluff of the Night exchanges in a bout."""
    exchanges = log.get("exchanges") or []
    ko_ex = None
    bluff_ex = None
    best_bluff_score = -1

    for e in exchanges:
        tags = set(e.get("tags") or [])
        w = (e.get("outcome") or {}).get("winner")
        if "ko" in tags and w:
            ko_ex = {
                "n": e["n"],
                "round": e["round"],
                "exchange": e["exchange"],
                "winner_side": w,
                "fighter": log["fighters"][w]["name"],
                "move": e[w]["move"],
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
                        "damage": dmg,
                        "summary": e["outcome"]["summary"],
                    }

    return {"ko_of_the_night": ko_ex, "bluff_of_the_night": bluff_ex}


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

    for award_slot in ("ko_of_the_night", "bluff_of_the_night"):
        hit = awards.get(award_slot)
        s = slots.get(award_slot)
        if hit and s:
            shown.append({
                "slot": award_slot,
                "name": s["name"],
                "is_placeholder": bool(s.get("is_placeholder", True)),
                "url": s.get("url", ""),
                "impressions": 1,
                "context": f"R{hit['round']}E{hit['exchange']}",
                "exchange_n": hit["n"],
            })

    return shown
