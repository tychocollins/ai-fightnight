"""Build a self-contained HTML broadcast replay for any afl.bout/1 JSON log."""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "web" / "replay.html"
EMBED_MARKER = "/* __AFL_EMBED__ */"


def render_replay_html(log: dict) -> str:
    """Embed a bout log into web/replay.html and return standalone HTML."""
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    # Escape '</' so embedded JSON can never prematurely close a <script> tag.
    safe_json = json.dumps(log).replace("</", "<\\/")
    return tpl.replace(EMBED_MARKER, f"window.__AFL_BOUT__ = {safe_json};", 1)


def write_replay(log: dict, out_path: str | Path) -> Path:
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render_replay_html(log), encoding="utf-8")
    return dest
