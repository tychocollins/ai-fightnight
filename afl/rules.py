"""Fight rules: moves, damage table, and the resolve step.

All numbers live in RULES so rehearsal tuning only touches one dict.
They are the v1 spec's starting values, not tuned yet.
"""
from __future__ import annotations

from dataclasses import dataclass, field

STRIKE, GRAPPLE, BLOCK, SPECIAL = "STRIKE", "GRAPPLE", "BLOCK", "SPECIAL"
MOVES = (STRIKE, GRAPPLE, BLOCK, SPECIAL)

RULES = {
    "start_hp": 100,
    "rounds": 3,
    "exchanges_per_round": 5,
    "special_uses": 2,
    # winner -> {loser: damage dealt to loser}
    # v2 table (Tycho, 2026-12-02): SPECIAL is a guard-breaker. It beats
    # BLOCK and is interrupted by STRIKE and GRAPPLE.
    # v0.2 spec: Strike interrupts for 15, Grapple smothers for 10.
    "beats": {
        STRIKE: {GRAPPLE: 15, SPECIAL: 15},
        GRAPPLE: {BLOCK: 20, SPECIAL: 10},
        BLOCK: {},  # Block never deals damage on its own; see counters
        SPECIAL: {BLOCK: 30},
    },
    # attacker -> {defender: counter damage the ATTACKER takes}
    "counters": {
        STRIKE: {BLOCK: 15},
    },
    # same move: damage each side takes (missing = stalemate, 0)
    "mirror": {STRIKE: 5, SPECIAL: 15},
    # GUESS: what happens if a fighter picks SPECIAL with no uses left.
    # Spec doesn't say. We convert it to BLOCK and log it as illegal.
    "illegal_special_becomes": BLOCK,
}


@dataclass
class Outcome:
    move_a: str
    move_b: str
    dmg_to_a: int
    dmg_to_b: int
    kind: str  # "a_wins" | "b_wins" | "mirror" | "stalemate"
    summary: str
    extra: dict = field(default_factory=dict)


def resolve(move_a: str, move_b: str, rules: dict = RULES) -> Outcome:
    """Resolve one simultaneous exchange. Pure function, no state."""
    if move_a == move_b:
        d = rules["mirror"].get(move_a, 0)
        if d:
            return Outcome(move_a, move_b, d, d, "mirror",
                           f"{move_a} meets {move_b}: both take {d}")
        return Outcome(move_a, move_b, 0, 0, "stalemate",
                       f"{move_a} vs {move_b}: stalemate")

    a_hits = rules["beats"].get(move_a, {}).get(move_b)
    b_hits = rules["beats"].get(move_b, {}).get(move_a)
    a_countered = rules["counters"].get(move_a, {}).get(move_b)
    b_countered = rules["counters"].get(move_b, {}).get(move_a)

    if a_hits:
        return Outcome(move_a, move_b, 0, a_hits, "a_wins",
                       f"{move_a} beats {move_b} for {a_hits}")
    if b_hits:
        return Outcome(move_a, move_b, b_hits, 0, "b_wins",
                       f"{move_b} beats {move_a} for {b_hits}")
    if a_countered:  # B's move (Block) beat A's attack
        return Outcome(move_a, move_b, a_countered, 0, "b_wins",
                       f"{move_b} counters {move_a} for {a_countered}")
    if b_countered:
        return Outcome(move_a, move_b, 0, b_countered, "a_wins",
                       f"{move_a} counters {move_b} for {b_countered}")
    return Outcome(move_a, move_b, 0, 0, "stalemate",
                   f"{move_a} vs {move_b}: stalemate")


def payoff_matrix(rules: dict = RULES) -> dict:
    """Net HP swing for row player (damage dealt - damage taken)."""
    return {a: {b: (o := resolve(a, b, rules)).dmg_to_b - o.dmg_to_a
                for b in MOVES} for a in MOVES}


STIPULATIONS = {
    "no_specials": {
        "label": "No Specials",
        "description": "SPECIAL moves are banned — pure STRIKE, GRAPPLE, and BLOCK.",
        "overrides": {"special_uses": 0},
    },
    "truth_r3": {
        "label": "Truth Serum Round 3",
        "description": "In Round 3, any move called in your taunt MUST be played truthfully (lying is flagged as a stipulation violation).",
        "overrides": {"truth_round": 3},
    },
    "high_stakes": {
        "label": "Glass Cannon (75 HP)",
        "description": "Both fighters start at 75 HP for faster knockouts.",
        "overrides": {"start_hp": 75},
    },
    "double_specials": {
        "label": "Double Specials (4 Uses)",
        "description": "Each fighter enters with 4 SPECIAL uses instead of 2.",
        "overrides": {"special_uses": 4},
    },
}


def apply_stipulation(rules: dict = RULES, stipulation: str | None = None) -> dict:
    """Return a copy of rules with a fan-voted stipulation applied."""
    import copy
    out = copy.deepcopy(rules)
    if not stipulation:
        return out
    spec = STIPULATIONS.get(stipulation)
    if not spec:
        raise ValueError(f"unknown stipulation {stipulation!r}; choose from {', '.join(STIPULATIONS)}")
    out.update(spec["overrides"])
    out["stipulation"] = {"id": stipulation, "label": spec["label"], "description": spec["description"]}
    return out


def rules_text(rules: dict = RULES) -> str:
    """Plain-English rules block for the system prompt, built from the table."""
    b, c, m = rules["beats"], rules["counters"], rules["mirror"]
    lines = [
        f"- Each fighter starts at {rules['start_hp']} HP. The fight is "
        f"{rules['rounds']} rounds of {rules['exchanges_per_round']} exchanges. "
        "0 HP is a KO and ends the fight. Otherwise the fighter with more HP "
        "at the end wins the judges' decision; equal HP is a draw.",
        f"- You have {rules['special_uses']} SPECIALs per fight.",
    ]
    if rules.get("stipulation"):
        st = rules["stipulation"]
        lines.append(f"- FAN STIPULATION ({st['label']}): {st['description']}")
    for mv in MOVES:
        wins = [f"{o} ({d} damage to them)" for o, d in b.get(mv, {}).items()]
        wins += [f"{att} (the attacker takes a {d} counter)"
                 for att, d in ((a, c[a][mv]) for a in c if mv in c[a])]
        loses = [o for o in MOVES if mv in b.get(o, {})]
        loses += [o for o in c.get(mv, {})]
        lines.append(f"- {mv} beats {', '.join(wins) or 'nothing'}; "
                     f"loses to {', '.join(loses) or 'nothing'}.")
    same = [f"{mv} vs {mv} costs each {d} HP" for mv, d in m.items()]
    lines.append("- Same move: " + ", ".join(same) + "; anything else is a stalemate.")
    return "\n".join(lines)
