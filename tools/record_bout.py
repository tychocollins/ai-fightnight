#!/usr/bin/env python3
"""Export broadcast MP4 videos (16:9 full bout + 9:16 social clips) from an AFL bout log.

Dev-only tool: requires Playwright (with Chromium) and ffmpeg on PATH.
The core match engine in afl/ remains Python standard library only.

Usage:
    python3 tools/record_bout.py sample_logs/2026-12-03_6662fa4d7bd1.json
    python3 tools/record_bout.py logs/bout.json --out-dir out --only ko,bluff
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from afl import replay as replay_mod  # noqa: E402


def _check_dependencies() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit(
            "Error: ffmpeg was not found on PATH.\n"
            "Install it first (e.g. `brew install ffmpeg` on macOS or `sudo apt-get install ffmpeg` on Ubuntu)."
        )
    try:
        import playwright  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "Error: Python package 'playwright' is not installed.\n"
            "Install with: pip install playwright && python3 -m playwright install chromium"
        ) from exc
    return ffmpeg


def _find_audio_asset(assets_dir: Path) -> Path | None:
    """Return an optional background/crowd/stinger audio file from assets/ if present."""
    if not assets_dir.is_dir():
        return None
    preferred = (
        "crowd.mp3", "crowd.wav", "crowd.m4a",
        "stinger.mp3", "stinger.wav", "stinger.m4a",
        "bgm.mp3", "bgm.wav", "bgm.m4a",
    )
    for name in preferred:
        p = assets_dir / name
        if p.is_file():
            return p
    for ext in ("*.mp3", "*.wav", "*.m4a", "*.aac", "*.ogg"):
        matches = sorted(assets_dir.glob(ext))
        if matches:
            return matches[0]
    return None


def _pick_bluff_exchange_n(log: dict) -> int | None:
    """Pick the highest-impact bluff exchange number (or highest-damage fallback)."""
    exchanges = log.get("exchanges") or []
    if not exchanges:
        return None

    best_n = None
    best_score = -1
    for ex in exchanges:
        tags = ex.get("tags") or []
        dmg_a = (ex.get("A") or {}).get("damage_taken") or 0
        dmg_b = (ex.get("B") or {}).get("damage_taken") or 0
        dmg = max(dmg_a, dmg_b)
        bluffed = bool((ex.get("A") or {}).get("bluffed") or (ex.get("B") or {}).get("bluffed"))
        score = 0
        if any(t.startswith("bluff_landed_") for t in tags):
            score = 1000 + dmg
        elif any(t.startswith("read_the_bluff_") for t in tags):
            score = 700 + dmg
        elif any(t.startswith("confessional_backfire_") for t in tags):
            score = 600 + dmg
        elif bluffed:
            score = 300 + dmg
        else:
            score = dmg
        if score > best_score:
            best_score = score
            best_n = ex.get("n")
    return best_n


def _pick_finish_exchange_n(log: dict) -> tuple[int | None, bool]:
    """Return (exchange_n, is_ko) for the finishing exchange."""
    exchanges = log.get("exchanges") or []
    if not exchanges:
        return None, False
    for ex in reversed(exchanges):
        if "ko" in (ex.get("tags") or []):
            return ex.get("n"), True
    return exchanges[-1].get("n"), False


def _pick_mic_round(log: dict) -> int | None:
    """Pick the best mic_time round if present in the log."""
    mics = log.get("mic_time") or []
    if not mics:
        return None
    best = max(
        mics,
        key=lambda m: len((m.get("A") or {}).get("roast") or "")
        + len((m.get("B") or {}).get("roast") or ""),
    )
    return best.get("after_round")


def _exchange_span(timeline: list[dict], ex_n: int) -> tuple[int, int] | None:
    """Return (first_idx, last_idx) covering all beats of exchange `ex_n`."""
    indices = [s["index"] for s in timeline if s.get("exchange_n") == ex_n]
    if not indices:
        return None
    return min(indices), max(indices)


def _build_clip_plans(log: dict, timeline: list[dict], only: set[str] | None) -> list[dict]:
    plans: list[dict] = []
    if not timeline:
        return plans

    def want(key: str) -> bool:
        return not only or key in only

    if want("full"):
        plans.append({
            "key": "full",
            "filename": "full_169.mp4",
            "clip": "169",
            "width": 1920,
            "height": 1080,
            "from_idx": 0,
            "to_idx": len(timeline) - 1,
        })

    if want("ko"):
        fin_n, is_ko = _pick_finish_exchange_n(log)
        span = _exchange_span(timeline, fin_n) if fin_n is not None else None
        if span:
            start_i, end_i = span
            # On non-KO decisions, include the official result outro right after the final exchange.
            if not is_ko:
                outro = next((s["index"] for s in timeline if s.get("type") == "outro"), None)
                if outro is not None and outro > end_i:
                    end_i = outro
            plans.append({
                "key": "ko",
                "filename": "clip_ko_916.mp4",
                "clip": "916",
                "width": 1080,
                "height": 1920,
                "from_idx": start_i,
                "to_idx": end_i,
            })

    if want("bluff"):
        bluff_n = _pick_bluff_exchange_n(log)
        span = _exchange_span(timeline, bluff_n) if bluff_n is not None else None
        if span:
            plans.append({
                "key": "bluff",
                "filename": "clip_bluff_916.mp4",
                "clip": "916",
                "width": 1080,
                "height": 1920,
                "from_idx": span[0],
                "to_idx": span[1],
            })

    if want("mic"):
        mic_round = _pick_mic_round(log)
        if mic_round is not None:
            mic_step = next(
                (s["index"] for s in timeline if s.get("type") == "mic" and s.get("round") == mic_round),
                None,
            )
            if mic_step is None:
                mic_step = next((s["index"] for s in timeline if s.get("type") == "mic"), None)
            if mic_step is not None:
                plans.append({
                    "key": "mic",
                    "filename": "clip_mic_916.mp4",
                    "clip": "916",
                    "width": 1080,
                    "height": 1920,
                    "from_idx": mic_step,
                    "to_idx": mic_step,
                })

    return plans


def _transcode_to_mp4(
    ffmpeg_bin: str,
    src_webm: Path,
    dest_mp4: Path,
    *,
    audio_asset: Path | None = None,
) -> None:
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_webm)]

    if audio_asset is not None:
        cmd += [
            "-stream_loop", "-1",
            "-i", str(audio_asset),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-filter:a", "volume=0.28",
            "-shortest",
        ]
    else:
        cmd += [
            "-f", "lavfi",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-shortest",
        ]

    cmd += [
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(dest_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {proc.stderr.strip()}")


def record_bout(
    log_path: Path,
    *,
    out_base: Path = Path("out"),
    sponsors_path: Path | None = None,
    assets_dir: Path = Path("assets"),
    only: set[str] | None = None,
    speed: int = 1,
    skin: str = "ppv",
) -> list[Path]:
    ffmpeg_bin = _check_dependencies()
    from playwright.sync_api import sync_playwright

    log = json.loads(log_path.read_text(encoding="utf-8"))
    bout_id = str(log.get("bout_id") or log_path.stem)
    out_dir = out_base / bout_id
    out_dir.mkdir(parents=True, exist_ok=True)
    audio_asset = _find_audio_asset(assets_dir)

    html = replay_mod.render_replay_html(log, sponsors_path=sponsors_path)
    written: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="afl_record_") as tmp:
        tmp_path = Path(tmp)
        html_file = tmp_path / "replay.html"
        html_file.write_text(html, encoding="utf-8")
        base_url = html_file.resolve().as_uri()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                # 1) Probe timeline indices with broadcast=1 so indices match exactly.
                probe_ctx = browser.new_context(viewport={"width": 1280, "height": 720})
                probe_page = probe_ctx.new_page()
                probe_page.goto(f"{base_url}?broadcast=1&voice=0", wait_until="domcontentloaded")
                probe_page.wait_for_function("() => Array.isArray(window.__AFL_TIMELINE__)", timeout=15000)
                timeline = probe_page.evaluate("() => window.__AFL_TIMELINE__")
                probe_ctx.close()

                plans = _build_clip_plans(log, timeline, only)
                if not plans:
                    print("No clips scheduled for this bout.", file=sys.stderr)
                    return written

                # 2) Record each clip in a clean video context.
                for plan in plans:
                    w, h = plan["width"], plan["height"]
                    rec_dir = tmp_path / f"rec_{plan['key']}"
                    rec_dir.mkdir(parents=True, exist_ok=True)

                    q = {
                        "broadcast": "1",
                        "autoplay": "1",
                        "clip": plan["clip"],
                        "from": str(plan["from_idx"]),
                        "to": str(plan["to_idx"]),
                        "voice": "0",
                        "speed": str(speed),
                    }
                    if skin == "arcade" and plan["clip"] == "169":
                        q["skin"] = "arcade"
                    url = f"{base_url}?{urllib.parse.urlencode(q)}"

                    step_count = max(1, plan["to_idx"] - plan["from_idx"] + 1)
                    timeout_ms = max(45_000, int((step_count * 7500) / max(1, speed)))

                    print(
                        f"[{plan['key']}] Recording {w}x{h} steps {plan['from_idx']}..{plan['to_idx']} "
                        f"-> {out_dir / plan['filename']} ...",
                        flush=True,
                    )

                    ctx = browser.new_context(
                        viewport={"width": w, "height": h},
                        record_video_dir=str(rec_dir),
                        record_video_size={"width": w, "height": h},
                        device_scale_factor=1,
                    )
                    page = ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_function("() => window.__AFL_DONE__ === true", timeout=timeout_ms)
                    page.wait_for_timeout(450)
                    video_path = Path(page.video.path())
                    ctx.close()

                    dest = out_dir / plan["filename"]
                    _transcode_to_mp4(ffmpeg_bin, video_path, dest, audio_asset=audio_asset)
                    written.append(dest)
                    print(f"[{plan['key']}] Saved {dest} ({dest.stat().st_size / 1024:.1f} KiB)", flush=True)
            finally:
                browser.close()

    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Render 16:9 full-bout and 9:16 highlight MP4 clips from an AI Fight League bout JSON log."
    )
    ap.add_argument("log", type=Path, help="Path to an afl.bout/1 JSON log file")
    ap.add_argument("--out-dir", type=Path, default=Path("out"), help="Output base directory (default: out)")
    ap.add_argument("--sponsors", type=Path, default=None, help="Optional sponsors.json path")
    ap.add_argument("--assets", type=Path, default=Path("assets"), help="Optional directory containing audio stinger/crowd files")
    ap.add_argument("--only", type=str, default="", help="Comma-separated subset: full,ko,bluff,mic")
    ap.add_argument("--speed", type=int, choices=(1, 2), default=1, help="Playback speed multiplier (1 or 2)")
    ap.add_argument("--skin", choices=("ppv", "arcade"), default="ppv", help="16:9 visual skin (ppv or arcade)")
    args = ap.parse_args(argv)

    if not args.log.is_file():
        raise SystemExit(f"Error: bout log not found: {args.log}")

    only = {k.strip().lower() for k in args.only.split(",") if k.strip()} or None
    files = record_bout(
        args.log,
        out_base=args.out_dir,
        sponsors_path=args.sponsors,
        assets_dir=args.assets,
        only=only,
        speed=args.speed,
        skin=args.skin,
    )
    print(f"Done. Exported {len(files)} video(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
