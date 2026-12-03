"""Build self-contained HTML pages for AI Fight League:
  - Broadcast replay page (web/replay.html) with embedded bout JSON + sponsors
  - League rankings page (web/rankings.html) with embedded rankings JSON + donation link
"""
from __future__ import annotations

import json
from pathlib import Path

from . import sponsors as sponsors_mod

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
TEMPLATE_PATH = WEB_DIR / "replay.html"
RANKINGS_TEMPLATE_PATH = WEB_DIR / "rankings.html"
EMBED_MARKER = "/* __AFL_EMBED__ */"


def _safe_json(obj) -> str:
    # Escape '</' so embedded JSON can never prematurely close a <script> tag.
    return json.dumps(obj).replace("</", "<\\/")


def render_replay_html(log: dict, *,
                       sponsors_path: str | Path | None = None,
                       sponsor_cfg: dict | None = None) -> str:
    """Embed a bout log and resolved sponsor/donation config into web/replay.html."""
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    cfg = sponsor_cfg if sponsor_cfg is not None else sponsors_mod.load_sponsor_config(
        sponsors_path, embed_images=True
    )
    payload = (
        f"window.__AFL_BOUT__ = {_safe_json(log)};\n"
        f"window.__AFL_SPONSORS__ = {_safe_json(cfg)};"
    )
    return tpl.replace(EMBED_MARKER, payload, 1)


def write_replay(log: dict, out_path: str | Path, *,
                 sponsors_path: str | Path | None = None,
                 sponsor_cfg: dict | None = None) -> Path:
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        render_replay_html(log, sponsors_path=sponsors_path, sponsor_cfg=sponsor_cfg),
        encoding="utf-8",
    )
    return dest


def render_rankings_html(rankings_data: dict, *,
                         sponsors_path: str | Path | None = None,
                         sponsor_cfg: dict | None = None) -> str:
    """Embed rankings snapshot and optional donation link into web/rankings.html."""
    tpl = RANKINGS_TEMPLATE_PATH.read_text(encoding="utf-8")
    cfg = sponsor_cfg if sponsor_cfg is not None else sponsors_mod.load_sponsor_config(
        sponsors_path, embed_images=True
    )
    payload = (
        f"window.__AFL_RANKINGS__ = {_safe_json(rankings_data)};\n"
        f"window.__AFL_SPONSORS__ = {_safe_json(cfg)};"
    )
    return tpl.replace(EMBED_MARKER, payload, 1)


def write_rankings_page(rankings_data: dict, out_path: str | Path, *,
                        sponsors_path: str | Path | None = None,
                        sponsor_cfg: dict | None = None) -> Path:
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        render_rankings_html(rankings_data, sponsors_path=sponsors_path, sponsor_cfg=sponsor_cfg),
        encoding="utf-8",
    )
    return dest
