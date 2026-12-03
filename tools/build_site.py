#!/usr/bin/env python3
"""Build the static public website for AI Fight League (GitHub Pages & Vercel).

Python 3.10+ standard library only (zero external dependencies).

Outputs into `--out` (default: site/):
  - index.html & replay.html   Latest official aired bout (or pre-season sample preview)
  - rankings.html              Official Elo rankings rebuilt from aired_logs/ + roster.json
  - rankings.json              Public JSON standings & belt history for researchers
  - how-it-works.html          Methodology (rendered from docs/methodology.md) + raw log archive
  - bouts/<bout_id>.html       Permanent shareable replay page for each aired bout
  - logs/<bout_id>.json        Raw afl.bout/1 JSON log for each aired bout
  - .nojekyll                  Disables Jekyll processing on GitHub Pages
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from afl import rankings, replay, roster as roster_mod, show, sponsors  # noqa: E402

SECRET_PATTERNS = (
    re.compile(r"sk-or-(?:v1-)?[A-Za-z0-9_-]{12,}"),
    re.compile(r"Authorization\s*:\s*Bearer\s+\S+", re.I),
    re.compile(r"OPENROUTER_API_KEY\s*=\s*\S+"),
)


def assert_no_secrets(text: str, *, label: str = "output") -> None:
    """Fail loudly if an API key or Authorization header ever appears in logs or built HTML."""
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            raise RuntimeError(f"Secret/header pattern detected in {label} — refusing to publish.")


def validate_aired_log(log: dict, *, label: str = "bout log") -> None:
    """Enforce that only valid, official aired=true bouts enter aired_logs/ and rankings."""
    if not isinstance(log, dict):
        raise ValueError(f"{label}: expected a JSON object")
    if log.get("schema") != "afl.bout/1":
        raise ValueError(f"{label}: unsupported schema {log.get('schema')!r}")
    card = log.get("card") or {}
    if card.get("aired") is not True:
        raise ValueError(f"{label}: bout is not marked aired=true; refusing to include in aired_logs")
    method = (log.get("result") or {}).get("method")
    if method == "NO CONTEST":
        raise ValueError(f"{label}: NO CONTEST bouts cannot be published to aired_logs")
    if not log.get("exchanges"):
        raise ValueError(f"{label}: bout has no exchanges")
    assert_no_secrets(json.dumps(log), label=label)


def _inline_md(text: str) -> str:
    s = html_mod.escape(text, quote=True)
    # Links: [label](url) — allow only safe http(s) or relative links
    def _link(m):
        lbl, href = m.group(1), m.group(2)
        if re.match(r"^(https?://|[A-Za-z0-9_./#-]+)$", href):
            target = ' target="_blank" rel="noopener noreferrer"' if href.startswith("http") else ""
            return f'<a href="{href}"{target}>{lbl}</a>'
        return lbl
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
    return s


def markdown_to_html(md_text: str) -> str:
    """Minimal safe stdlib Markdown -> HTML renderer for docs/methodology.md."""
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        # Headings
        hm = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{_inline_md(hm.group(2).strip())}</h{lvl}>")
            i += 1
            continue
        # Simple pipe table
        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", lines[i + 1]):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{_inline_md(h)}</th>" for h in headers)
            trs = "".join(
                "<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in r) + "</tr>"
                for r in rows
            )
            out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
            continue
        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]).strip())
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline_md(x)}</li>" for x in items) + "</ul>")
            continue
        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip())
                i += 1
            out.append("<ol>" + "".join(f"<li>{_inline_md(x)}</li>" for x in items) + "</ol>")
            continue
        # Paragraph
        para = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if not nxt or re.match(r"^(#{1,3}\s+|[-*]\s+|\d+\.\s+)", nxt):
                break
            para.append(nxt)
            i += 1
        out.append(f"<p>{_inline_md(' '.join(para))}</p>")
    return "\n".join(out)


def _render_replay_with_site_context(
    log: dict,
    *,
    sponsor_cfg: dict,
    archive: list[dict],
    root_prefix: str = "",
    log_href: str = "",
) -> str:
    tpl = replay.TEMPLATE_PATH.read_text(encoding="utf-8")
    payload = (
        f"window.__AFL_BOUT__ = {replay._safe_json(log)};\n"
        f"window.__AFL_SPONSORS__ = {replay._safe_json(sponsor_cfg)};\n"
        f"window.__AFL_ARCHIVE__ = {replay._safe_json(archive)};\n"
        f"window.__AFL_ROOT__ = {replay._safe_json(root_prefix)};\n"
        f"window.__AFL_LOG_HREF__ = {replay._safe_json(log_href)};"
    )
    return tpl.replace(replay.EMBED_MARKER, payload, 1)


def _render_how_it_works(
    methodology_html: str,
    *,
    sponsor_cfg: dict,
    archive: list[dict],
) -> str:
    tpl = (replay.WEB_DIR / "how-it-works.html").read_text(encoding="utf-8")
    payload = (
        f"window.__AFL_METHODOLOGY_HTML__ = {replay._safe_json(methodology_html)};\n"
        f"window.__AFL_SPONSORS__ = {replay._safe_json(sponsor_cfg)};\n"
        f"window.__AFL_ARCHIVE__ = {replay._safe_json(archive)};"
    )
    return tpl.replace(replay.EMBED_MARKER, payload, 1)


def _load_aired_logs(aired_dir: Path) -> list[tuple[Path, dict]]:
    if not aired_dir.is_dir():
        return []
    loaded = []
    for p in sorted(aired_dir.glob("*.json")):
        raw = p.read_text(encoding="utf-8")
        assert_no_secrets(raw, label=str(p))
        log = json.loads(raw)
        validate_aired_log(log, label=str(p))
        loaded.append((p, log))
    loaded.sort(key=lambda item: (item[1].get("created_at") or "", item[0].name))
    return loaded


def _build_rankings_snapshot(aired_logs: list[tuple[Path, dict]], roster_data: dict) -> dict:
    db = rankings.connect(":memory:")
    for p, log in aired_logs:
        card = log.get("card") or {}
        rankings.record_bout(
            db, log,
            aired=True,
            title=bool(card.get("title")),
            log_path=f"logs/{log['bout_id']}.json",
        )
    rankings.assign_nicknames(db)
    snap = rankings.export_json(db)
    db.close()

    roster_fighters = (roster_data or {}).get("fighters") or {}
    seen = set()
    for row in snap["standings"]:
        m = row["model"]
        seen.add(m)
        prof = roster_fighters.get(m)
        if prof:
            row["fight_nickname"] = prof.get("fight_nickname") or row.get("nickname")
            row["signature_special"] = prof.get("signature_special")
            row["outfit"] = prof.get("outfit")

    # Append debuted roster fighters who haven't aired yet so the board shows the full league
    next_rank = len(snap["standings"]) + 1
    for m, prof in roster_fighters.items():
        if m in seen:
            continue
        snap["standings"].append({
            "rank": next_rank,
            "model": m,
            "name": show.short_name(m),
            "nickname": prof.get("fight_nickname"),
            "fight_nickname": prof.get("fight_nickname"),
            "signature_special": prof.get("signature_special"),
            "outfit": prof.get("outfit"),
            "elo": 1500.0,
            "champion": False,
            "bouts": 0, "wins": 0, "losses": 0, "draws": 0,
            "record": "0-0-0",
            "ko_wins": 0, "ko_rate": None,
            "bluff_pct": None, "bluff_read_pct": None, "read_pct": None,
            "stat_bouts": 0,
        })
        next_rank += 1
    return snap


def build_site(
    *,
    aired_dir: Path = REPO_ROOT / "aired_logs",
    out_dir: Path = REPO_ROOT / "site",
    roster_path: Path = REPO_ROOT / "roster.json",
    sponsors_path: Path = REPO_ROOT / "sponsors.json",
    methodology_path: Path = REPO_ROOT / "docs" / "methodology.md",
    sample_dir: Path = REPO_ROOT / "sample_logs",
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "bouts").mkdir(parents=True, exist_ok=True)
    (out_dir / "logs").mkdir(parents=True, exist_ok=True)

    sponsor_cfg = sponsors.load_sponsor_config(sponsors_path, embed_images=True)
    roster_data = roster_mod.load_roster(roster_path) if roster_path.is_file() else {"fighters": {}}
    aired_logs = _load_aired_logs(aired_dir)

    # Build archive index (newest first for display)
    archive = []
    for _, log in reversed(aired_logs):
        bid = log["bout_id"]
        fa = show.short_name(log["fighters"]["A"]["name"])
        fb = show.short_name(log["fighters"]["B"]["name"])
        res = log.get("result") or {}
        w_side = res.get("winner")
        w_name = show.short_name(log["fighters"][w_side]["name"]) if w_side in ("A", "B") else "Draw"
        method = res.get("method") or "FINAL"
        fhp = res.get("final_hp") or {}
        archive.append({
            "bout_id": bid,
            "date": (log.get("created_at") or "")[:10],
            "title": f"{fa} vs {fb}",
            "method": method,
            "is_title": bool((log.get("card") or {}).get("title")),
            "result_summary": f"{w_name} ({method}, {fhp.get('A', 0)}–{fhp.get('B', 0)} HP)",
            "replay_href": f"bouts/{bid}.html",
            "json_href": f"logs/{bid}.json",
        })

    # Write individual aired bout pages and raw JSON logs
    for _, log in aired_logs:
        bid = log["bout_id"]
        raw_json = json.dumps(log, indent=2)
        assert_no_secrets(raw_json, label=f"logs/{bid}.json")
        (out_dir / "logs" / f"{bid}.json").write_text(raw_json, encoding="utf-8")

        bout_html = _render_replay_with_site_context(
            log,
            sponsor_cfg=sponsor_cfg,
            archive=archive,
            root_prefix="../",
            log_href=f"../logs/{bid}.json",
        )
        assert_no_secrets(bout_html, label=f"bouts/{bid}.html")
        (out_dir / "bouts" / f"{bid}.html").write_text(bout_html, encoding="utf-8")

    # Main landing page (index.html + replay.html): latest aired bout, or sample preview before Bout #1
    if aired_logs:
        featured_log = aired_logs[-1][1]
        featured_json_href = f"logs/{featured_log['bout_id']}.json"
    else:
        featured_log = None
        if sample_dir.is_dir():
            for sp in sorted(sample_dir.glob("*.json"), reverse=True):
                try:
                    cand = json.loads(sp.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(cand, dict) and cand.get("schema") == "afl.bout/1":
                    featured_log = cand
                    break
        featured_json_href = ""

    if featured_log is not None:
        index_html = _render_replay_with_site_context(
            featured_log,
            sponsor_cfg=sponsor_cfg,
            archive=archive,
            root_prefix="",
            log_href=featured_json_href,
        )
    else:
        index_html = replay.TEMPLATE_PATH.read_text(encoding="utf-8")
    assert_no_secrets(index_html, label="index.html")
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    (out_dir / "replay.html").write_text(index_html, encoding="utf-8")

    # Rankings page + public rankings.json
    snap = _build_rankings_snapshot(aired_logs, roster_data)
    rankings_json = json.dumps(snap, indent=2)
    assert_no_secrets(rankings_json, label="rankings.json")
    (out_dir / "rankings.json").write_text(rankings_json, encoding="utf-8")

    rankings_html = replay.render_rankings_html(snap, sponsor_cfg=sponsor_cfg)
    assert_no_secrets(rankings_html, label="rankings.html")
    (out_dir / "rankings.html").write_text(rankings_html, encoding="utf-8")

    # How It Works page (renders docs/methodology.md)
    md_src = methodology_path.read_text(encoding="utf-8") if methodology_path.is_file() else ""
    method_html = markdown_to_html(md_src) if md_src.strip() else ""
    how_html = _render_how_it_works(method_html, sponsor_cfg=sponsor_cfg, archive=archive)
    assert_no_secrets(how_html, label="how-it-works.html")
    (out_dir / "how-it-works.html").write_text(how_html, encoding="utf-8")

    # GitHub Pages marker
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "aired_bouts": len(aired_logs),
        "fighters_ranked": len(snap["standings"]),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the static AI Fight League website (GitHub Pages / Vercel).")
    ap.add_argument("--aired-dir", type=Path, default=REPO_ROOT / "aired_logs")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "site")
    ap.add_argument("--roster", type=Path, default=REPO_ROOT / "roster.json")
    ap.add_argument("--sponsors", type=Path, default=REPO_ROOT / "sponsors.json")
    ap.add_argument("--methodology", type=Path, default=REPO_ROOT / "docs" / "methodology.md")
    ap.add_argument("--validate-log", type=Path, default=None,
                    help="Validate a single bout JSON log as an official aired=true bout (no secrets) and exit.")
    args = ap.parse_args(argv)

    if args.validate_log is not None:
        raw = args.validate_log.read_text(encoding="utf-8")
        assert_no_secrets(raw, label=str(args.validate_log))
        validate_aired_log(json.loads(raw), label=str(args.validate_log))
        print(f"OK: {args.validate_log} is a valid official aired=true bout with zero secret leaks.")
        return 0

    summary = build_site(
        aired_dir=args.aired_dir,
        out_dir=args.out,
        roster_path=args.roster,
        sponsors_path=args.sponsors,
        methodology_path=args.methodology,
    )
    print(f"Built site -> {summary['out_dir']} ({summary['aired_bouts']} aired bouts, {summary['fighters_ranked']} fighters).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
