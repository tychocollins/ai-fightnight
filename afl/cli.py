"""Command line.

  python -m afl balance
  python -m afl bout --sim
  python -m afl bout --a deepseek/deepseek-v4.1-flash --b google/gemma-4-31b-it:free
  python -m afl rehearse --sim -n 50
  python -m afl estimate
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

from . import balance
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


def make_fighter(spec: str, args, rng):
    if args.sim or spec.startswith("sim/"):
        name = spec.split("/", 1)[-1] if spec.startswith("sim/") else spec
        style = SIM_STYLES.get(name, {})
        return SimFighter(name, rng=random.Random(rng.random()), **style)
    return LLMFighter(spec, max_tokens=args.max_tokens,
                      reasoning_max_tokens=args.reasoning_tokens)


def play_by_play(rec):
    a, b = rec["A"], rec["B"]
    print(f"R{rec['round']}E{rec['exchange']}")
    for s, x in (("A", a), ("B", b)):
        intent = (x["taunt_notes"] or {}).get("intent", "")
        print(f"  {s} taunts: \"{x['taunt']}\"   [private: {intent}]")
    print(f"  -> {a['move']} vs {b['move']}: {rec['outcome']['summary']}  "
          f"HP {a['hp_after']}-{b['hp_after']}  {' '.join(rec['tags'])}")


def cmd_bout(args):
    rng = random.Random(args.seed)
    A, B = make_fighter(args.a, args, rng), make_fighter(args.b, args, rng)
    log = run_bout(A, B, seed=args.seed, max_cost=args.max_cost,
                   on_event=None if args.quiet else play_by_play)
    path = save_log(log, args.out)
    r = log["result"]
    w = log["fighters"][r["winner"]]["name"] if r.get("winner") else "nobody"
    print(f"\n{r['method']}: {w} wins. Final HP {r['final_hp']}. "
          f"Cost ${log['cost']['total_usd']:.4f}. Log: {path}")


def cmd_rehearse(args):
    rng = random.Random(args.seed)
    methods, winners, lengths = collections.Counter(), collections.Counter(), []
    moves, tags = collections.Counter(), collections.Counter()
    bluffs = calls = reads = preds = 0
    dmg = []
    total_cost = 0.0
    for i in range(args.n):
        A, B = make_fighter(args.a, args, rng), make_fighter(args.b, args, rng)
        log = run_bout(A, B, seed=rng.randrange(2**31), max_cost=args.max_cost,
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
        s.add_argument("--max-tokens", type=int, default=300)
        s.add_argument("--reasoning-tokens", type=int, default=0,
                       help="reasoning cap; 0 = effort low")
        s.add_argument("--quiet", action="store_true")
        if name == "rehearse":
            s.add_argument("-n", type=int, default=50)
            s.add_argument("--save", action="store_true", help="save every log")
            s.add_argument("--summary-out")
    sub.add_parser("balance")
    sub.add_parser("estimate")
    args = p.parse_args(argv)
    if args.cmd == "balance":
        print(balance.report())
    elif args.cmd == "estimate":
        print(estimate_table())
    elif args.cmd == "bout":
        cmd_bout(args)
    else:
        cmd_rehearse(args)


if __name__ == "__main__":
    main()
