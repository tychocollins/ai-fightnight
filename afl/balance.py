"""Move-table balance checks (no API calls)."""
from __future__ import annotations

from .rules import MOVES, RULES, SPECIAL, payoff_matrix


def equilibrium(rules=RULES, allow_special=True, iters=200_000):
    """Mixed-strategy equilibrium of the one-shot exchange game via
    fictitious play. The game is symmetric and zero-sum in net HP swing.
    Ignores the 2-use limit on SPECIAL, so treat SPECIAL's share as
    'how attractive it is', not how often it can be played."""
    moves = [m for m in MOVES if allow_special or m != SPECIAL]
    pm = payoff_matrix(rules)
    counts = {m: 1 for m in moves}
    for _ in range(iters):
        tot = sum(counts.values())
        best = max(moves, key=lambda a: sum(pm[a][b] * counts[b] for b in moves) / tot)
        counts[best] += 1
    tot = sum(counts.values())
    mix = {m: counts[m] / tot for m in moves}
    ev = {a: sum(pm[a][b] * mix[b] for b in moves) for a in moves}
    return mix, ev


def report(rules=RULES) -> str:
    pm = payoff_matrix(rules)
    w = 9
    lines = ["Net HP swing for the row player (dealt - taken):",
             " " * w + "".join(f"{m:>{w}}" for m in MOVES)]
    for a in MOVES:
        lines.append(f"{a:<{w}}" + "".join(f"{pm[a][b]:>{w}}" for b in MOVES))
    for label, allow in (("with SPECIAL available", True), ("SPECIALs spent", False)):
        mix, ev = equilibrium(rules, allow)
        lines.append(f"\nEquilibrium mix, {label}:")
        lines.append("  " + ", ".join(f"{m} {p:.0%}" for m, p in mix.items()))
        lines.append("  EV of each move vs that mix: " +
                     ", ".join(f"{m} {v:+.1f}" for m, v in ev.items()))
    return "\n".join(lines)
