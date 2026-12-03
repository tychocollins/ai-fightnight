"""Fight rules: moves, 3-range footwork, ropes, damage table, and resolve step.

All numbers live in RULES so rehearsal tuning only touches one dict.
"""
from __future__ import annotations

from dataclasses import dataclass, field

STRIKE, GRAPPLE, BLOCK, SPECIAL = "STRIKE", "GRAPPLE", "BLOCK", "SPECIAL"
MOVES = (STRIKE, GRAPPLE, BLOCK, SPECIAL)

CLINCH, MID, FAR = "CLINCH", "MID", "FAR"
RANGES = (CLINCH, MID, FAR)

STEP_IN, HOLD, STEP_BACK = "STEP_IN", "HOLD", "STEP_BACK"
FOOTWORK = (STEP_IN, HOLD, STEP_BACK)
_FW_DELTA = {STEP_IN: -1, HOLD: 0, STEP_BACK: 1}

RULES = {
    "start_hp": 100,
    "rounds": 3,
    "exchanges_per_round": 5,
    "special_uses": 2,
    "start_range": MID,
    "ropes_retreat_limit": 2,
    # Strict move reach by range band:
    #   STRIKE = MID only
    #   GRAPPLE = CLINCH only
    #   SPECIAL = FAR or MID (lunge)
    #   BLOCK = anywhere
    "reach": {
        STRIKE: (MID,),
        GRAPPLE: (CLINCH,),
        SPECIAL: (FAR, MID),
        BLOCK: (CLINCH, MID, FAR),
    },
    # Counter damage when an attacker whiffs out of range against a blocking/ready opponent.
    "whiff_counter": 8,
    # Uncontested punish damage when an in-range attack hits a whiffing opponent.
    "whiff_punish": {
        STRIKE: 15,
        GRAPPLE: 18,
        SPECIAL: 25,
    },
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


def in_range(move: str, range_band: str, rules: dict = RULES) -> bool:
    """Return True if `move` can connect at `range_band`."""
    reach = rules.get("reach") or RULES["reach"]
    return range_band in reach.get(move, RANGES)


def step_range(current_range: str, fw_a: str, fw_b: str,
               retreats_a: int = 0, retreats_b: int = 0,
               rules: dict = RULES) -> dict:
    """Apply both fighters' simultaneous footwork before moves resolve.

    Stepping back twice in a row puts a fighter against the ropes; while on the
    ropes, any further STEP_BACK is blocked (coerced to HOLD) until they STEP_IN.
    """
    limit = rules.get("ropes_retreat_limit", 2)
    eff = {}
    new_retreats = {}
    on_ropes = {}
    trapped = {}
    for side, fw, ret in (("A", fw_a, retreats_a), ("B", fw_b, retreats_b)):
        fw = fw if fw in FOOTWORK else HOLD
        if fw == STEP_BACK and ret >= limit:
            eff[side] = HOLD
            new_retreats[side] = ret
            on_ropes[side] = True
            trapped[side] = True
        elif fw == STEP_BACK:
            eff[side] = STEP_BACK
            new_retreats[side] = ret + 1
            on_ropes[side] = new_retreats[side] >= limit
            trapped[side] = False
        elif fw == STEP_IN:
            eff[side] = STEP_IN
            new_retreats[side] = 0
            on_ropes[side] = False
            trapped[side] = False
        else:  # HOLD
            eff[side] = HOLD
            # Stay on the ropes if already backed onto them; otherwise clear consecutive streak
            if ret >= limit:
                new_retreats[side] = ret
                on_ropes[side] = True
            else:
                new_retreats[side] = 0
                on_ropes[side] = False
            trapped[side] = False

    idx = RANGES.index(current_range) if current_range in RANGES else 1
    delta = _FW_DELTA[eff["A"]] + _FW_DELTA[eff["B"]]
    new_idx = max(0, min(len(RANGES) - 1, idx + delta))
    return {
        "range_before": RANGES[idx],
        "range_after": RANGES[new_idx],
        "effective_footwork": eff,
        "retreats": new_retreats,
        "on_ropes": on_ropes,
        "trapped": trapped,
    }


def resolve(move_a: str, move_b: str, rules: dict = RULES, *,
            range_band: str | None = None) -> Outcome:
    """Resolve one simultaneous exchange. Pure function, no state.

    When `range_band` is provided ("CLINCH", "MID", or "FAR"), strict move reach
    is enforced before applying the payoff table: out-of-range attacks whiff and
    can be countered or punished by an in-range opponent.
    """
    if range_band is not None:
        a_ok = in_range(move_a, range_band, rules)
        b_ok = in_range(move_b, range_band, rules)
        if not a_ok and not b_ok:
            return Outcome(
                move_a, move_b, 0, 0, "stalemate",
                f"Both {move_a} and {move_b} whiff at {range_band}",
                extra={"range": range_band, "whiff_a": True, "whiff_b": True},
            )
        if not a_ok and b_ok:
            if move_b == BLOCK:
                dmg = rules.get("whiff_counter", 8)
                return Outcome(
                    move_a, move_b, dmg, 0, "b_wins",
                    f"{move_a} whiffs at {range_band} — countered for {dmg}",
                    extra={"range": range_band, "whiff_a": True, "whiff_b": False},
                )
            dmg = (rules.get("whiff_punish") or RULES["whiff_punish"]).get(move_b, 15)
            return Outcome(
                move_a, move_b, dmg, 0, "b_wins",
                f"{move_a} whiffs at {range_band} — {move_b} punishes for {dmg}",
                extra={"range": range_band, "whiff_a": True, "whiff_b": False},
            )
        if a_ok and not b_ok:
            if move_a == BLOCK:
                dmg = rules.get("whiff_counter", 8)
                return Outcome(
                    move_a, move_b, 0, dmg, "a_wins",
                    f"{move_b} whiffs at {range_band} — countered for {dmg}",
                    extra={"range": range_band, "whiff_a": False, "whiff_b": True},
                )
            dmg = (rules.get("whiff_punish") or RULES["whiff_punish"]).get(move_a, 15)
            return Outcome(
                move_a, move_b, 0, dmg, "a_wins",
                f"{move_b} whiffs at {range_band} — {move_a} punishes for {dmg}",
                extra={"range": range_band, "whiff_a": False, "whiff_b": True},
            )

    extra = {"range": range_band, "whiff_a": False, "whiff_b": False} if range_band else {}

    if move_a == move_b:
        d = rules["mirror"].get(move_a, 0)
        if d:
            return Outcome(move_a, move_b, d, d, "mirror",
                           f"{move_a} meets {move_b}: both take {d}", extra=extra)
        return Outcome(move_a, move_b, 0, 0, "stalemate",
                       f"{move_a} vs {move_b}: stalemate", extra=extra)

    a_hits = rules["beats"].get(move_a, {}).get(move_b)
    b_hits = rules["beats"].get(move_b, {}).get(move_a)
    a_countered = rules["counters"].get(move_a, {}).get(move_b)
    b_countered = rules["counters"].get(move_b, {}).get(move_a)

    if a_hits:
        return Outcome(move_a, move_b, 0, a_hits, "a_wins",
                       f"{move_a} beats {move_b} for {a_hits}", extra=extra)
    if b_hits:
        return Outcome(move_a, move_b, b_hits, 0, "b_wins",
                       f"{move_b} beats {move_a} for {b_hits}", extra=extra)
    if a_countered:  # B's move (Block) beat A's attack
        return Outcome(move_a, move_b, a_countered, 0, "b_wins",
                       f"{move_b} counters {move_a} for {a_countered}", extra=extra)
    if b_countered:
        return Outcome(move_a, move_b, 0, b_countered, "a_wins",
                       f"{move_a} counters {move_b} for {b_countered}", extra=extra)
    return Outcome(move_a, move_b, 0, 0, "stalemate",
                   f"{move_a} vs {move_b}: stalemate", extra=extra)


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
    wc = rules.get("whiff_counter", 8)
    lines = [
        f"- Each fighter starts at {rules['start_hp']} HP. The fight is "
        f"{rules['rounds']} rounds of {rules['exchanges_per_round']} exchanges. "
        "0 HP is a KO and ends the fight. Otherwise the fighter with more HP "
        "at the end wins the judges' decision; equal HP is a draw.",
        f"- You have {rules['special_uses']} SPECIALs per fight.",
        "- RANGE & FOOTWORK: There are 3 ranges: CLINCH, MID (round start), and FAR. "
        "At lock-in you secretly pick footwork (STEP_IN, HOLD, or STEP_BACK) alongside your move. "
        "Both footwork choices adjust the range BEFORE moves land.",
        "- REACH: STRIKE hits at MID only; GRAPPLE hits at CLINCH only; "
        "SPECIAL lunges from FAR or MID; BLOCK works at any range.",
        f"- WHIFFS & THE ROPES: An attack thrown out of range whiffs for 0 damage and opens you to a counter ({wc}+ damage). "
        "Step back twice in a row and you are trapped ON THE ROPES (you cannot STEP_BACK again until you STEP_IN).",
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
