"""Rankings: Elo, W-L-D records, the title belt, per-model stats, nicknames.

Storage is one SQLite file (default league.db). Bout logs stay the source of
truth: the database can always be rebuilt from them with `afl rebuild`.

Only bouts recorded as aired count toward Elo, records and the belt.
Rehearsals can be stored with aired=False for stats without touching ranks.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

START_ELO = 1500.0
K = 32
NICKNAME_MIN_BOUTS = 3  # GUESS: spec says "after the first few bouts"

SCHEMA = """
CREATE TABLE IF NOT EXISTS fighters (
    model        TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    elo          REAL NOT NULL DEFAULT 1500,
    nickname     TEXT,
    nickname_locked INTEGER NOT NULL DEFAULT 0,
    first_seen   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bouts (
    bout_id      TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    recorded_at  TEXT NOT NULL,
    log_path     TEXT,
    a_model      TEXT NOT NULL REFERENCES fighters(model),
    b_model      TEXT NOT NULL REFERENCES fighters(model),
    winner_model TEXT,
    method       TEXT NOT NULL,
    ended_round  INTEGER,
    ended_exchange INTEGER,
    aired        INTEGER NOT NULL,
    title_fight  INTEGER NOT NULL,
    elo_a_before REAL, elo_b_before REAL, elo_a_after REAL, elo_b_after REAL
);
CREATE TABLE IF NOT EXISTS bout_stats (
    bout_id      TEXT NOT NULL REFERENCES bouts(bout_id),
    model        TEXT NOT NULL REFERENCES fighters(model),
    side         TEXT NOT NULL,
    exchanges    INTEGER, damage_dealt INTEGER, specials_used INTEGER,
    calls        INTEGER, bluffs INTEGER,
    opp_bluffs   INTEGER, bluffs_read INTEGER,
    predictions  INTEGER, reads_correct INTEGER,
    PRIMARY KEY (bout_id, side)
);
CREATE TABLE IF NOT EXISTS belt (
    reign        INTEGER PRIMARY KEY AUTOINCREMENT,
    model        TEXT NOT NULL REFERENCES fighters(model),
    won_bout     TEXT NOT NULL,
    won_at       TEXT NOT NULL,
    lost_bout    TEXT,
    lost_at      TEXT,
    defenses     INTEGER NOT NULL DEFAULT 0
);
"""


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path = "league.db") -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def expected(r_a: float, r_b: float) -> float:
    return 1.0 / (1.0 + 10 ** ((r_b - r_a) / 400))


def elo_update(r_a: float, r_b: float, score_a: float, k: float = K):
    e = expected(r_a, r_b)
    return r_a + k * (score_a - e), r_b + k * ((1 - score_a) - (1 - e))


def _ensure_fighter(db, model, name, when):
    db.execute("INSERT OR IGNORE INTO fighters(model, display_name, elo, first_seen) "
               "VALUES (?, ?, ?, ?)", (model, name or model, START_ELO, when))


def champion(db):
    row = db.execute("SELECT * FROM belt WHERE lost_bout IS NULL "
                     "ORDER BY reign DESC LIMIT 1").fetchone()
    return row["model"] if row else None


def record_bout(db, log: dict, *, aired: bool = True, title: bool = False,
                log_path: str | None = None) -> dict:
    """Store one bout log. Idempotent: a bout_id already stored is skipped.
    Returns a summary of what changed (Elo deltas, belt changes)."""
    bid = log["bout_id"]
    if db.execute("SELECT 1 FROM bouts WHERE bout_id = ?", (bid,)).fetchone():
        return {"bout_id": bid, "skipped": "already recorded"}
    fa, fb = log["fighters"]["A"], log["fighters"]["B"]
    a, b = fa["model"], fb["model"]
    if a == b:
        raise ValueError("a model can't fight itself in a ranked bout")
    when = log.get("created_at", _now())
    _ensure_fighter(db, a, fa.get("name"), when)
    _ensure_fighter(db, b, fb.get("name"), when)
    res = log["result"]
    side = res.get("winner")
    winner = {"A": a, "B": b}.get(side)
    method = res["method"]
    counts = aired and method != "NO CONTEST"

    ra = db.execute("SELECT elo FROM fighters WHERE model=?", (a,)).fetchone()[0]
    rb = db.execute("SELECT elo FROM fighters WHERE model=?", (b,)).fetchone()[0]
    na, nb = ra, rb
    if counts:
        score = {"A": 1.0, "B": 0.0}.get(side, 0.5)
        na, nb = elo_update(ra, rb, score)
        db.execute("UPDATE fighters SET elo=? WHERE model=?", (na, a))
        db.execute("UPDATE fighters SET elo=? WHERE model=?", (nb, b))

    db.execute(
        "INSERT INTO bouts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, when, _now(), log_path, a, b, winner, method,
         res.get("round"), res.get("exchange"), int(aired), int(title),
         ra, rb, na, nb))

    for s, model in (("A", a), ("B", b)):
        o = "B" if s == "A" else "A"
        ex = log["exchanges"]
        preds = [e for e in ex if e[s].get("read_correct") is not None]
        opp_bluffs = [e for e in ex if e[o].get("bluffed")]
        db.execute("INSERT INTO bout_stats VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
            bid, model, s, len(ex),
            sum(e[o]["damage_taken"] for e in ex),
            sum(e[s]["move"] == "SPECIAL" for e in ex),
            sum(bool(e[s].get("claimed_move")) for e in ex),
            sum(bool(e[s].get("bluffed")) for e in ex),
            len(opp_bluffs),
            sum(bool(e[s].get("read_correct")) for e in opp_bluffs),
            len(preds),
            sum(bool(e[s]["read_correct"]) for e in preds)))

    belt_note = _update_belt(db, bid, when, a, b, winner, title and counts)
    db.commit()
    return {"bout_id": bid, "winner": winner, "method": method, "aired": aired,
            "elo": {a: round(na - ra, 1), b: round(nb - rb, 1)}, "belt": belt_note}


def _update_belt(db, bid, when, a, b, winner, is_title):
    if not is_title:
        return None
    champ = champion(db)
    if champ is None:
        # Vacant belt: the winner of the first title fight takes it.
        if winner:
            db.execute("INSERT INTO belt(model, won_bout, won_at) VALUES (?,?,?)",
                       (winner, bid, when))
            return f"{winner} wins the vacant title"
        return "title stays vacant (no winner)"
    if champ not in (a, b):
        raise ValueError(f"title fight must include the champion ({champ})")
    if winner == champ or winner is None:
        # GUESS: a draw means the champion keeps the belt (boxing rule).
        db.execute("UPDATE belt SET defenses = defenses + 1 "
                   "WHERE model=? AND lost_bout IS NULL", (champ,))
        return f"{champ} defends the title"
    db.execute("UPDATE belt SET lost_bout=?, lost_at=? WHERE model=? AND lost_bout IS NULL",
               (bid, when, champ))
    db.execute("INSERT INTO belt(model, won_bout, won_at) VALUES (?,?,?)", (winner, bid, when))
    return f"{winner} takes the title from {champ}"


def standings(db, include_rehearsals: bool = False) -> list[dict]:
    """Ranked table. Records and Elo count aired bouts only; with
    include_rehearsals, the behavior stats (bluff/read) use every bout."""
    champ = champion(db)
    rows = []
    for f in db.execute("SELECT * FROM fighters ORDER BY elo DESC"):
        m = f["model"]
        aired = db.execute(
            "SELECT * FROM bouts WHERE aired=1 AND method != 'NO CONTEST' "
            "AND (a_model=? OR b_model=?)", (m, m)).fetchall()
        w = sum(r["winner_model"] == m for r in aired)
        l = sum(r["winner_model"] not in (None, m) for r in aired)
        d = sum(r["winner_model"] is None for r in aired)
        kos = sum(r["winner_model"] == m and r["method"] == "KO" for r in aired)
        where = "" if include_rehearsals else "AND b.aired=1"
        st = db.execute(
            f"SELECT SUM(calls) calls, SUM(bluffs) bluffs, SUM(opp_bluffs) ob, "
            f"SUM(bluffs_read) br, SUM(predictions) p, SUM(reads_correct) rc, "
            f"SUM(damage_dealt) dmg, COUNT(*) n "
            f"FROM bout_stats s JOIN bouts b USING(bout_id) "
            f"WHERE s.model=? AND b.method != 'NO CONTEST' {where}", (m,)).fetchone()
        pct = lambda x, y: round(x / y, 3) if y else None
        rows.append({
            "model": m, "name": f["display_name"], "nickname": f["nickname"],
            "elo": round(f["elo"], 1), "champion": m == champ,
            "bouts": len(aired), "wins": w, "losses": l, "draws": d,
            "record": f"{w}-{l}-{d}", "ko_wins": kos,
            "ko_rate": pct(kos, len(aired)),
            "bluff_pct": pct(st["bluffs"] or 0, st["calls"] or 0),
            "bluff_read_pct": pct(st["br"] or 0, st["ob"] or 0),
            "read_pct": pct(st["rc"] or 0, st["p"] or 0),
            "stat_bouts": st["n"],
        })
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def contender(db) -> str | None:
    """Top-ranked fighter who isn't the champion (gets the monthly title shot)."""
    champ = champion(db)
    for r in standings(db):
        if r["model"] != champ and r["bouts"] > 0:
            return r["model"]
    return None


# Each nickname goes to the fighter with the most extreme stat, once each.
# GUESS: the spec only names "The Snake"; the rest are placeholders to edit.
NICKNAMES = [
    ("The Snake",        "bluff_pct",      max),
    ("The Mind Reader",  "bluff_read_pct", max),
    ("The Finisher",     "ko_rate",        max),
    ("The Straight Shooter", "bluff_pct",  min),
]


def assign_nicknames(db, include_rehearsals=False) -> dict:
    rows = [r for r in standings(db, include_rehearsals)
            if r["stat_bouts"] >= NICKNAME_MIN_BOUTS]
    locked = {r["model"] for r in db.execute(
        "SELECT model FROM fighters WHERE nickname_locked=1")}
    taken = {r["nickname"] for r in db.execute(
        "SELECT nickname FROM fighters WHERE nickname_locked=1 AND nickname IS NOT NULL")}
    given = {}
    for nick, stat, pick in NICKNAMES:
        if nick in taken:
            continue
        pool = [r for r in rows if r[stat] is not None
                and r["model"] not in locked and r["model"] not in given]
        if not pool:
            continue
        best = pick(pool, key=lambda r: r[stat])
        given[best["model"]] = nick
    db.execute("UPDATE fighters SET nickname=NULL WHERE nickname_locked=0")
    for m, nick in given.items():
        db.execute("UPDATE fighters SET nickname=? WHERE model=?", (nick, m))
    db.commit()
    return given


def set_nickname(db, model: str, nickname: str | None):
    """Manual nickname. Locked so automatic assignment won't overwrite it."""
    db.execute("UPDATE fighters SET nickname=?, nickname_locked=? WHERE model=?",
               (nickname, int(bool(nickname)), model))
    db.commit()


def rebuild(db_path, log_files, manifest: dict | None = None):
    """Recreate the database from logs, oldest first. manifest maps
    bout_id -> {"aired": bool, "title": bool}; logs default to the 'card'
    field in each log (card.aired / card.title)."""
    p = Path(db_path)
    if p.exists():
        p.unlink()
    db = connect(p)
    logs = []
    for f in log_files:
        log = json.loads(Path(f).read_text())
        logs.append((log["created_at"], f, log))
    for _, f, log in sorted(logs, key=lambda t: t[0]):
        opts = (manifest or {}).get(log["bout_id"], {})
        card = log.get("card") or {}
        record_bout(db, log, log_path=str(f),
                    aired=opts.get("aired", card.get("aired", False)),
                    title=opts.get("title", card.get("title", False)))
    return db


def export_json(db) -> dict:
    """Snapshot for the website's rankings page."""
    hist = [dict(r) for r in db.execute("SELECT * FROM belt ORDER BY reign")]
    return {"generated_at": _now(), "champion": champion(db),
            "contender": contender(db), "standings": standings(db),
            "belt_history": hist}
