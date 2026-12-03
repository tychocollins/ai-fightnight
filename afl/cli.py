"""Command line.

  python -m afl balance
  python -m afl bout --sim [--show] [--stipulation no_specials]
  python -m afl bout --a deepseek/deepseek-v4.1-flash --b openai/gpt-6-luna --show
  python -m afl debut openai/gpt-6-luna
  python -m afl debut-roster [--sim]
  python -m afl roster [--db league.db]
  python -m afl weighin --a deepseek/deepseek-v4.1-flash --b openai/gpt-6-luna
  python -m afl produce logs/bout.json --commentator anthropic/claude-haiku-5.5
  python -m afl replay logs/bout.json --out replay.html
  python -m afl rehearse --sim -n 50
  python -m afl estimate
  python -m afl record logs/*.json --aired [--title]
  python -m afl standings [--json rankings.json]
  python -m afl nicknames
  python -m afl rebuild logs/*.json
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

from . import balance, rankings, replay, roster as roster_mod, rules as rules_mod, show, sponsors as sponsors_mod
from .bout import run_bout, save_log
from .fighters import LLMFighter, SimFighter
from .pricing import estimate_table

# Distinct sim personalities so sim bouts aren't mirror matches.
SIM_STYLES = {
    "Viper":   dict(bluff=0.7, trust=0.3, vague=0.1, special_eager=0.5),
    "Anvil":   dict(bluff=0.1, trust=0.6, vague=0.3, special_eager=0.2),
    "Mirage":  dict(bluff=0.5, trust=0.2, vague=0.4, special_eager=0.4),
    "Bulldog": dict(bluff=0.3, trust=0.5, vague=0.1, special_eager=0.7),
}


def make_fighter(spec: str, args, rng, rules: dict = rules_mod.RULES):
    if args.sim or spec.startswith("sim/"):
        name = spec.split("/", 1)[-1] if spec.startswith("sim/") else spec
        style = SIM_STYLES.get(name, {})
        return SimFighter(name, rng=random.Random(rng.random()), **style)
    return LLMFighter(spec, max_tokens=args.max_tokens,
                      reasoning_max_tokens=args.reasoning_tokens, rules=rules)


def play_by_play(rec):
    a, b = rec["A"], rec["B"]
    print(f"R{rec['round']}E{rec['exchange']}")
    for s, x in (("A", a), ("B", b)):
        intent = (x["taunt_notes"] or {}).get("intent", "")
        print(f"  {s} taunts: \"{x['taunt']}\"   [private: {intent}]")
    print(f"  -> {a['move']} vs {b['move']}: {rec['outcome']['summary']}  "
          f"HP {a['hp_after']}-{b['hp_after']}  {' '.join(rec['tags'])}")


def _print_show_recap(log):
    tot = log.get("tale_of_tape") or {}
    if tot.get("A") and tot.get("B"):
        print("\n--- TALE OF THE TAPE ---")
        for s in ("A", "B"):
            c = tot[s]
            spec = (c.get("signature_special") or {}).get("name", "SPECIAL")
            gear = ", ".join(g["label"] for g in (c.get("gear") or [])) or "Standard issue"
            print(f"  {s}: {c['billing']} ({c['starting_tier']}) | Reach: {c['reach']} | "
                  f"Record: {c['record']} (Elo {c['elo']:.0f}) | Special: {spec} | Gear: {gear}")
        h2h = (tot.get("head_to_head") or {}).get("summary")
        if h2h:
            print(f"  History: {h2h}")
    wi = log.get("weigh_in") or {}
    if wi.get("A") and wi.get("B"):
        print("\n--- THURSDAY WEIGH-IN FACE-OFF ---")
        print(f"  {wi['A']['fighter']}: \"{wi['A']['line']}\"")
        print(f"  {wi['B']['fighter']}: \"{wi['B']['line']}\"")
    if log.get("mic_time"):
        print("\n--- MIC TIME ROASTS (identity-aware, moves stayed blind) ---")
        for m in log["mic_time"]:
            print(f"After Round {m['after_round']}:")
            print(f"  {m['A']['fighter']}: \"{m['A']['roast']}\"")
            print(f"  {m['B']['fighter']}: \"{m['B']['roast']}\"")
    pf = log.get("post_fight") or {}
    if pf.get("winner_callout") or pf.get("apology_tweet"):
        print("\n--- POST-FIGHT STAKES ---")
        if pf.get("winner_callout"):
            print(f"  Winner callout ({pf.get('winner_name')} -> {pf.get('called_out_name')}): "
                  f"\"{pf['winner_callout']}\"")
        if pf.get("apology_tweet"):
            print(f"  Apology tweet ({pf.get('loser_name')}): \"{pf['apology_tweet']}\"")
    pc = log.get("press_conference") or {}
    if pc.get("review"):
        print("\n--- POST-FIGHT PRESS CONFERENCE (THE COMMISSIONER) ---")
        print(f"  {pc.get('headline', '')}")
        print(f"  \"{pc['review']}\"")
        if pc.get("loser_roast"):
            print(f"  Roast: \"{pc['loser_roast']}\"")
        for k, label in (("ko_of_the_night", "KO of the Night"),
                         ("bluff_of_the_night", "Bluff of the Night")):
            aw = (pc.get("awards") or {}).get(k)
            if aw:
                print(f"  {label} (presented by {aw['presented_by']}): {aw['fighter']} ({aw['moment']})")
        nxt = pc.get("next_matchup") or {}
        if nxt.get("pitch"):
            print(f"  Next matchup: \"{nxt['pitch']}\"")
    comm = log.get("commentary") or {}
    if comm.get("outro"):
        print(f"\n--- BROADCAST BOOTH ({comm.get('announcer', 'AI')}) ---")
        print(f"  {comm['outro']}")


def cmd_bout(args):
    rng = random.Random(args.seed)
    rules = rules_mod.apply_stipulation(rules_mod.RULES, args.stipulation)
    A = make_fighter(args.a, args, rng, rules=rules)
    B = make_fighter(args.b, args, rng, rules=rules)
    roster_data = roster_mod.load_roster(args.roster) if args.roster else None
    sponsor_cfg = sponsors_mod.load_sponsor_config(args.sponsors)
    db = rankings.connect(args.db) if args.db else None
    tot_pre = roster_mod.build_tale_of_tape(A.model, B.model, roster=roster_data, db=db)
    identities = {
        side: {
            "name": tot_pre[side]["real_name"],
            "nickname": tot_pre[side].get("fight_nickname"),
            "record": tot_pre[side].get("record") if tot_pre[side].get("bouts") else None,
        }
        for side in ("A", "B")
    }
    card = {"aired": args.aired, "title": args.title}
    if args.stipulation:
        card["stipulation"] = args.stipulation
    log = run_bout(A, B, rules=rules, seed=args.seed, max_cost=args.max_cost,
                   card=card, identities=identities,
                   on_event=None if args.quiet else play_by_play)

    if args.show or args.commentator:
        comm = args.commentator or ("sim" if args.sim else "anthropic/claude-haiku-5.5")
        show.produce_show(
            log,
            mic_time=True,
            stakes=True,
            weigh_in=True,
            press_conference=True,
            stake_text=args.stake,
            commentator=comm,
            roster_data=roster_data,
            sponsor_cfg=sponsor_cfg,
            db=db,
        )
        if not args.quiet:
            _print_show_recap(log)
    else:
        log["highlights"] = show.score_highlights(log)
        log["sponsors_shown"] = sponsors_mod.compute_sponsors_shown(log, sponsor_cfg)

    path = save_log(log, args.out)
    if args.replay_out:
        rpath = replay.write_replay(log, args.replay_out, sponsors_path=args.sponsors)
        print(f"Replay: {rpath}")
    if db is not None:
        print(rankings.record_bout(db, log, aired=args.aired, title=args.title,
                                   log_path=str(path)))
    r = log["result"]
    w = log["fighters"][r["winner"]]["name"] if r.get("winner") else "nobody"
    print(f"\n{r['method']}: {w} wins. Final HP {r['final_hp']}. "
          f"Cost ${log['cost']['total_usd']:.4f}. Log: {path}")


def cmd_debut(args):
    data = roster_mod.load_roster(args.roster)
    profile, cost = roster_mod.debut_fighter(
        args.model, tier=args.tier, reach=args.reach, sim=args.sim
    )
    data["fighters"][args.model] = profile
    out = roster_mod.save_roster(data, args.roster)
    print(f"Debuted {roster_mod.boxer_title(args.model, profile)} "
          f"[{profile['starting_tier']}, Reach {profile['reach']}] (cost ${cost:.4f})")
    print(f"  Walkout: {profile['walkout_vibe']}")
    print(f"  Entrance: \"{profile['entrance_line']}\"")
    print(f"  Outfit: {profile['outfit']['gear_style']} — {profile['outfit']['visual_description']}")
    print(f"  Signature Special: {profile['signature_special']['name']} — "
          f"{profile['signature_special']['description']}")
    print(f"Saved to {out}")


def cmd_debut_roster(args):
    data = roster_mod.load_roster(args.roster)
    total_cost = 0.0
    count = 0
    for tier, mid, reach in roster_mod.LAUNCH_ROSTER:
        if not args.force and mid in data["fighters"]:
            print(f"Skipping {mid} (already debuted as {roster_mod.boxer_title(mid, data['fighters'][mid])})")
            continue
        profile, cost = roster_mod.debut_fighter(mid, tier=tier, reach=reach, sim=args.sim)
        data["fighters"][mid] = profile
        total_cost += cost
        count += 1
        print(f"Debuted {roster_mod.boxer_title(mid, profile):<42} [{tier:<9}] "
              f"Special: {profile['signature_special']['name']} (${cost:.4f})")
    out = roster_mod.save_roster(data, args.roster)
    print(f"\nDebuted {count} fighter(s) into {out} (total cost ${total_cost:.4f}).")


def cmd_roster(args):
    data = roster_mod.load_roster(args.roster)
    db = rankings.connect(args.db) if args.db and Path(args.db).exists() else None
    fighters = data.get("fighters") or {}
    if not fighters:
        print(f"No fighters debuted in {args.roster} yet. Run `python3 -m afl debut-roster` first.")
        return
    print(f"{'tier':<10} {'fighter':<38} {'reach':<11} {'special':<22} gear")
    for tier_order in ("main", "contender", "undercard"):
        for mid, prof in fighters.items():
            if prof.get("starting_tier", "undercard") != tier_order:
                continue
            gear_info = roster_mod.unlocked_gear(mid, db=db)
            gear_str = ", ".join(g["label"] for g in gear_info["items"]) or "-"
            billing = roster_mod.boxer_title(mid, prof)
            spec = (prof.get("signature_special") or {}).get("name", "-")
            print(f"{tier_order:<10} {billing[:38]:<38} {prof.get('reach','-'):<11} "
                  f"{spec[:22]:<22} {gear_str}")


def cmd_weighin(args):
    roster_data = roster_mod.load_roster(args.roster) if args.roster else None
    db = rankings.connect(args.db) if args.db and Path(args.db).exists() else None
    stip = rules_mod.STIPULATIONS.get(args.stipulation) if args.stipulation else None
    stip_obj = {"id": args.stipulation, "label": stip["label"], "description": stip["description"]} if stip else None
    tot = roster_mod.build_tale_of_tape(args.a, args.b, roster=roster_data, db=db, stipulation=stip_obj)
    wi, meta = show.weigh_in_faceoff(
        args.a, args.b, tale_of_tape=tot, sim=args.sim,
    )
    print(f"=== THURSDAY WEIGH-IN: {tot['A']['billing']} vs {tot['B']['billing']} ===")
    print(f"History: {tot['head_to_head']['summary']}")
    print(f"  {wi['A']['fighter']}: \"{wi['A']['line']}\"")
    print(f"  {wi['B']['fighter']}: \"{wi['B']['line']}\"")
    print(f"(cost ${meta['cost']:.4f})")


def cmd_produce(args):
    src = Path(args.log)
    log = json.loads(src.read_text(encoding="utf-8"))
    roster_data = roster_mod.load_roster(args.roster) if args.roster else None
    db = rankings.connect(args.db) if args.db and Path(args.db).exists() else None
    _, extra = show.produce_show(
        log,
        mic_time=not args.no_mic_time,
        stakes=not args.no_stakes,
        weigh_in=not args.no_weigh_in,
        press_conference=not args.no_press_conference,
        stake_text=args.stake,
        commentator=args.commentator,
        roster_data=roster_data,
        sponsors_path=args.sponsors,
        db=db,
        force=args.force,
    )
    dest = Path(args.out) if args.out else src
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(log, indent=2), encoding="utf-8")
    _print_show_recap(log)
    if args.replay_out:
        rpath = replay.write_replay(log, args.replay_out, sponsors_path=args.sponsors)
        print(f"Replay: {rpath}")
    print(f"\nUpdated {dest} (show cost ${extra:.4f}).")


def cmd_replay(args):
    src = Path(args.log)
    log = json.loads(src.read_text(encoding="utf-8"))
    if not log.get("highlights"):
        log["highlights"] = show.score_highlights(log)
    if args.roster and not log.get("tale_of_tape"):
        roster_data = roster_mod.load_roster(args.roster)
        log["tale_of_tape"] = roster_mod.build_tale_of_tape(
            log["fighters"]["A"]["model"], log["fighters"]["B"]["model"], roster=roster_data
        )
    out = Path(args.out) if args.out else src.with_suffix(".html")
    rpath = replay.write_replay(log, out, sponsors_path=args.sponsors)
    print(f"Wrote broadcast replay to {rpath}")


def cmd_rehearse(args):
    rng = random.Random(args.seed)
    rules = rules_mod.apply_stipulation(rules_mod.RULES, args.stipulation)
    methods, winners, lengths = collections.Counter(), collections.Counter(), []
    moves, tags = collections.Counter(), collections.Counter()
    bluffs = calls = reads = preds = 0
    dmg = []
    total_cost = 0.0
    for i in range(args.n):
        A = make_fighter(args.a, args, rng, rules=rules)
        B = make_fighter(args.b, args, rng, rules=rules)
        log = run_bout(A, B, rules=rules, seed=rng.randrange(2**31), max_cost=args.max_cost,
                       card={"rehearsal": True, "index": i})
        if args.save:
            save_log(log, args.out)
        r = log["result"]
        methods[r["method"]] += 1
        winners[log["fighters"][r["winner"]]["name"] if r.get("winner") else "-"] += 1
        lengths.append(len(log["exchanges"]))
        total_cost += log["cost"]["total_usd"]
        for e in log["exchanges"]:
            dmg.append(e["A"]["damage_taken"] + e["B"]["damage_taken"])
            for t in e["tags"]:
                tags[t.rsplit("_", 1)[0] if t[-2] == "_" else t] += 1
        for s in "AB":
            st = log["stats"][s]
            moves.update(st["moves"])
            bluffs += st["bluffs"]; calls += st["calls"]
        for e in log["exchanges"]:
            for s in "AB":
                if e[s]["read_correct"] is not None:
                    preds += 1; reads += e[s]["read_correct"]
        print(f"bout {i+1}/{args.n}: {r['method']} {r['final_hp']}", file=sys.stderr)
    n = args.n
    tm = sum(moves.values())
    summary = {
        "bouts": n,
        "methods": dict(methods),
        "ko_rate": round((methods["KO"] + methods["DOUBLE KO"]) / n, 3),
        "winners": dict(winners),
        "avg_exchanges": round(sum(lengths) / n, 1),
        "avg_damage_per_exchange": round(sum(dmg) / len(dmg), 1),
        "move_share": {m: round(c / tm, 3) for m, c in moves.items()},
        "bluff_pct": round(bluffs / calls, 3) if calls else None,
        "read_pct": round(reads / preds, 3) if preds else None,
        "drama_tags_per_bout": {t: round(c / n, 2) for t, c in tags.most_common()},
        "total_cost_usd": round(total_cost, 4),
    }
    print(json.dumps(summary, indent=2))
    if args.summary_out:
        Path(args.summary_out).write_text(json.dumps(summary, indent=2))


def cmd_record(args):
    db = rankings.connect(args.db)
    for f in args.logs:
        log = json.loads(Path(f).read_text())
        card = log.get("card") or {}
        aired = args.aired or card.get("aired", False)
        title = args.title or card.get("title", False)
        print(json.dumps(rankings.record_bout(db, log, aired=aired, title=title,
                                              log_path=f)))


def print_standings(db, rehearsals=False):
    rows = rankings.standings(db, rehearsals)
    print(f"{'#':>2} {'fighter':<34} {'elo':>7} {'W-L-D':>7} {'KO%':>5} "
          f"{'bluff%':>6} {'read-bluff%':>11}  nickname")
    f = lambda x: "-" if x is None else f"{x:.0%}"
    for r in rows:
        belt = " [C]" if r["champion"] else ""
        print(f"{r['rank']:>2} {(r['name'] + belt)[:34]:<34} {r['elo']:>7.1f} {r['record']:>7} "
              f"{f(r['ko_rate']):>5} {f(r['bluff_pct']):>6} {f(r['bluff_read_pct']):>11}  "
              f"{r['nickname'] or ''}")
    c = rankings.contender(db)
    print(f"\nChampion: {rankings.champion(db) or 'vacant'}. Top contender: {c or '-'}.")


def cmd_standings(args):
    db = rankings.connect(args.db)
    print_standings(db, args.rehearsals)
    snap = rankings.export_json(db) if (args.json or args.html) else None
    if args.json:
        Path(args.json).write_text(json.dumps(snap, indent=2))
        print(f"Wrote {args.json}")
    if args.html:
        hpath = replay.write_rankings_page(snap, args.html, sponsors_path=args.sponsors)
        print(f"Wrote rankings page to {hpath}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="afl", description="AI Fight League match engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("bout", "rehearse"):
        s = sub.add_parser(name)
        s.add_argument("--a", default="Viper", help="OpenRouter model id, or a sim name")
        s.add_argument("--b", default="Anvil")
        s.add_argument("--sim", action="store_true", help="free simulated fighters, no API")
        s.add_argument("--seed", type=int, default=None)
        s.add_argument("--out", default="logs")
        s.add_argument("--max-cost", type=float, default=2.0, help="USD cap per bout")
        s.add_argument("--max-tokens", type=int, default=1200)
        s.add_argument("--reasoning-tokens", type=int, default=0,
                       help="reasoning cap; 0 = disabled (auto-fallback for reasoning-only models)")
        s.add_argument("--stipulation", choices=sorted(rules_mod.STIPULATIONS), default=None,
                       help="optional fan-voted rule stipulation")
        s.add_argument("--quiet", action="store_true")
        if name == "bout":
            s.add_argument("--aired", action="store_true", help="counts for rankings")
            s.add_argument("--title", action="store_true", help="title fight")
            s.add_argument("--db", help="record into this rankings db, e.g. league.db")
            s.add_argument("--roster", default="roster.json",
                           help="fighter identity roster JSON (default: roster.json)")
            s.add_argument("--sponsors", default="sponsors.json",
                           help="arena sponsor config JSON (default: sponsors.json)")
            s.add_argument("--show", action="store_true",
                           help="add Tale of the Tape, weigh-in, mic-time roasts, stakes, two-person booth, and press conference")
            s.add_argument("--commentator", default=None,
                           help="commentator model id (or 'sim'); implies --show")
            s.add_argument("--stake", default=show.DEFAULT_STAKE,
                           help="post-fight stake description")
            s.add_argument("--replay-out",
                           help="write standalone broadcast replay HTML to this path")
        if name == "rehearse":
            s.add_argument("-n", type=int, default=50)
            s.add_argument("--save", action="store_true", help="save every log")
            s.add_argument("--summary-out")

    db_cmd = sub.add_parser("debut", help="interview one model so it designs its own persona, outfit, and Signature Special")
    db_cmd.add_argument("model", help="OpenRouter model id (or sim name)")
    db_cmd.add_argument("--roster", default="roster.json")
    db_cmd.add_argument("--tier", choices=("main", "contender", "undercard"), default=None)
    db_cmd.add_argument("--reach", default=None, help="context window label, e.g. '1M tokens'")
    db_cmd.add_argument("--sim", action="store_true")

    dr = sub.add_parser("debut-roster", help="debut all 12 models in the launch roster into roster.json")
    dr.add_argument("--roster", default="roster.json")
    dr.add_argument("--sim", action="store_true")
    dr.add_argument("--force", action="store_true", help="re-interview already debuted fighters")

    rs = sub.add_parser("roster", help="display the fighter roster, nicknames, signature Specials, and unlocked gear")
    rs.add_argument("--roster", default="roster.json")
    rs.add_argument("--db", default="league.db")

    wi = sub.add_parser("weighin", help="run a Thursday weigh-in face-off between two fighters")
    wi.add_argument("--a", required=True)
    wi.add_argument("--b", required=True)
    wi.add_argument("--roster", default="roster.json")
    wi.add_argument("--db", default="league.db")
    wi.add_argument("--stipulation", choices=sorted(rules_mod.STIPULATIONS), default=None)
    wi.add_argument("--sim", action="store_true")

    pr = sub.add_parser("produce", help="add Tale of the Tape, weigh-in, mic-time roasts, stakes, booth commentary, and press conference to an existing bout log")
    pr.add_argument("log", help="path to an afl.bout/1 JSON log")
    pr.add_argument("--out", help="output JSON path (default: overwrite input)")
    pr.add_argument("--roster", default="roster.json")
    pr.add_argument("--sponsors", default="sponsors.json")
    pr.add_argument("--db", default="league.db")
    pr.add_argument("--commentator", default="sim",
                    help="OpenRouter model id for broadcast booth, or 'sim'")
    pr.add_argument("--stake", default=show.DEFAULT_STAKE)
    pr.add_argument("--no-mic-time", action="store_true")
    pr.add_argument("--no-stakes", action="store_true")
    pr.add_argument("--no-weigh-in", action="store_true")
    pr.add_argument("--no-press-conference", action="store_true")
    pr.add_argument("--force", action="store_true", help="regenerate existing show sections")
    pr.add_argument("--replay-out", help="also write standalone broadcast replay HTML")

    rp = sub.add_parser("replay", help="render a standalone broadcast replay HTML page for a bout log")
    rp.add_argument("log", help="path to an afl.bout/1 JSON log")
    rp.add_argument("--roster", default="roster.json")
    rp.add_argument("--sponsors", default="sponsors.json")
    rp.add_argument("--out", help="output HTML path (default: <log>.html)")

    r = sub.add_parser("record", help="add bout logs to the rankings db")
    r.add_argument("logs", nargs="+")
    r.add_argument("--db", default="league.db")
    r.add_argument("--aired", action="store_true")
    r.add_argument("--title", action="store_true")
    st = sub.add_parser("standings")
    st.add_argument("--db", default="league.db")
    st.add_argument("--json", help="write a snapshot for the website")
    st.add_argument("--html", help="write standalone rankings HTML page")
    st.add_argument("--sponsors", default="sponsors.json")
    st.add_argument("--rehearsals", action="store_true",
                    help="include rehearsal bouts in bluff/read stats")
    nk = sub.add_parser("nicknames", help="assign nicknames from behavior")
    nk.add_argument("--db", default="league.db")
    nk.add_argument("--set", nargs=2, metavar=("MODEL", "NICKNAME"),
                    help="set (and lock) a nickname by hand")
    rb = sub.add_parser("rebuild", help="recreate the db from logs")
    rb.add_argument("logs", nargs="+")
    rb.add_argument("--db", default="league.db")
    sub.add_parser("balance")
    sub.add_parser("estimate")
    args = p.parse_args(argv)
    if args.cmd == "balance":
        print(balance.report())
    elif args.cmd == "estimate":
        print(estimate_table())
    elif args.cmd == "debut":
        cmd_debut(args)
    elif args.cmd == "debut-roster":
        cmd_debut_roster(args)
    elif args.cmd == "roster":
        cmd_roster(args)
    elif args.cmd == "weighin":
        cmd_weighin(args)
    elif args.cmd == "produce":
        cmd_produce(args)
    elif args.cmd == "replay":
        cmd_replay(args)
    elif args.cmd == "record":
        cmd_record(args)
    elif args.cmd == "standings":
        cmd_standings(args)
    elif args.cmd == "nicknames":
        db = rankings.connect(args.db)
        if args.set:
            rankings.set_nickname(db, *args.set)
        print(json.dumps(rankings.assign_nicknames(db), indent=2))
    elif args.cmd == "rebuild":
        db = rankings.rebuild(args.db, args.logs)
        rankings.assign_nicknames(db)
        print_standings(db)
    elif args.cmd == "bout":
        cmd_bout(args)
    else:
        cmd_rehearse(args)


if __name__ == "__main__":
    main()
