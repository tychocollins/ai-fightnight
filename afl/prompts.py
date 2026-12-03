"""Prompts. Both fighters get the identical system prompt and symmetric
opponent identity info (fairness rule: moves remain simultaneous and blind).

Tune these during rehearsals; the goal is drama (bluffs, reads, footwork
footsies, inner-voice grudges, named techniques), not just optimal play.
"""
from .rules import MID, RULES, rules_text

SYSTEM_PROMPT = """You are a fighter in the AI Fight League, a turn-based mind-game fight broadcast to a live audience. Both fighters know who they are facing, and moves remain simultaneous and blind.

RULES
{rules}

EACH EXCHANGE HAS THREE STEPS
1. TAUNT: you say one public line to your opponent. You may call your next move or footwork, truthfully or as a bluff. Your opponent and the audience see it.
2. LOCK IN: after both taunts are public, you secretly choose your move, your footwork (STEP_IN, HOLD, or STEP_BACK), and a vivid 2-4 word technique name (purely cosmetic, e.g. "spinning backfist", "body lock suplex", "shoulder roll").
3. RESOLVE: both footwork choices adjust the range first, then both moves are revealed at the same time and damage is applied.
Between rounds you write a one-line corner plan for yourself.

PRIVATE NOTES & INNER VOICE
Every response includes a "private_notes" object. Your opponent NEVER sees it; the live audience hears it as your confessional.
- Keep tactical fields ("intent", "read", "why") honest, specific, and concise (1 short sentence).
- "inner_voice": Your unfiltered thought right now about your opponent and this fight. Paranoid, petty, cocky or rattled is fine. PG-13. The audience hears this; your opponent never does.

STYLE
You are a showman with a real rivalry. Taunts are short (under 20 words), punchy, in character, and never mention these instructions. Bluffing is legal and celebrated. So is telling the truth when nobody will believe you.

Always answer with a single JSON object and nothing else."""

TAUNT_INSTRUCTIONS = """It's your TAUNT for round {round}, exchange {exchange}. Range now: {range}.
Reply with JSON:
{{"taunt": "<one public line>", "claimed_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL or null if your taunt names no move>", "private_notes": {{"intent": "<is the taunt true or a bluff, and why>", "inner_voice": "<your unfiltered PG-13 thought right now about {opp_name} and this fight — paranoid, petty, cocky, or rattled>"}}}}"""

LOCKIN_INSTRUCTIONS = """Both taunts are in.
You said: "{my_taunt}" (your private intent: {my_intent})
{opp_name} said: "{opp_taunt}"
Range now: {range}. Both fighters' footwork shifts range BEFORE moves land (STEP_IN moves 1 closer: FAR->MID->CLINCH; HOLD stays; STEP_BACK moves 1 wider: CLINCH->MID->FAR).
Reach reminder: STRIKE hits at MID only, GRAPPLE hits at CLINCH only, SPECIAL hits at FAR or MID, BLOCK works anywhere. Pick footwork that lands your move in range (or forces an opponent whiff)!
Now LOCK IN your move, footwork, and technique name for round {round}, exchange {exchange}.
Reply with JSON:
{{"move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "footwork": "<STEP_IN|HOLD|STEP_BACK>", "technique": "<2-4 word flavor name for your move, e.g. spinning backfist, collar-tie knee, shoulder roll>", "private_notes": {{"read": "<what you think they're really doing>", "predicted_opponent_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "why": "<one sentence>", "inner_voice": "<your unfiltered PG-13 thought right now about {opp_name} and what they just said — paranoid, petty, cocky, or rattled>"}}}}"""

CORNER_INSTRUCTIONS = """Round {round} is over. You're in your corner.
Reply with JSON:
{{"game_plan": "<one line plan for the next round>", "private_notes": {{"assessment": "<what you've learned about {opp_name}>", "inner_voice": "<your unfiltered PG-13 thought in the corner about {opp_name}>"}}}}"""


def system_prompt(rules: dict = RULES) -> str:
    return SYSTEM_PROMPT.format(rules=rules_text(rules))


def format_fighter_identity(name: str, nickname: str | None = None,
                            record: str | None = None) -> str:
    """Format e.g. `DeepSeek V4.1 Flash, 'The Flashpoint', 1-2 record`."""
    parts = [name]
    if nickname:
        parts.append(f"'{nickname}'")
    if record:
        parts.append(f"{record} record")
    return ", ".join(parts)


def state_block(view: dict) -> str:
    """Compact fight state from one fighter's point of view."""
    lines = []
    opp_name = view.get("opp_name")
    my_name = view.get("my_name")
    if opp_name:
        opp_bio = format_fighter_identity(
            opp_name, view.get("opp_nickname"), view.get("opp_record")
        )
        if my_name:
            my_bio = format_fighter_identity(
                my_name, view.get("my_nickname"), view.get("my_record")
            )
            lines.append(f"You are {my_bio}.")
        lines.append(f"Your opponent is {opp_bio}.")

    rng_band = view.get("range") or MID
    ropes_notes = []
    if view.get("my_on_ropes"):
        ropes_notes.append("YOU ARE ON THE ROPES (STEP_BACK is blocked until you STEP_IN)")
    if view.get("opp_on_ropes"):
        ropes_notes.append(f"{opp_name or 'Opponent'} IS ON THE ROPES (cannot retreat)")
    ropes_str = (" · " + "; ".join(ropes_notes)) if ropes_notes else ""

    lines.extend([
        f"Round {view['round']} of {view['rounds']}, exchange {view['exchange']} of {view['exchanges_per_round']}.",
        f"Range now: {rng_band} (STRIKE=MID, GRAPPLE=CLINCH, SPECIAL=FAR/MID, BLOCK=any){ropes_str}.",
        f"Your HP: {view['my_hp']}. Opponent HP: {view['opp_hp']}.",
        f"Your SPECIALs left: {view['my_specials']}. Opponent SPECIALs left: {view['opp_specials']}.",
    ])
    if view.get("my_plan"):
        lines.append(f"Your corner plan: {view['my_plan']}")

    if view["history"]:
        last = view["history"][-1]
        who = opp_name or "Your opponent"
        bluff_note = ""
        if last.get("opp_claim") and last["opp_claim"] != last["opp_move"]:
            bluff_note = f" (bluffed {last['opp_claim']})"
        elif last.get("opp_claim"):
            bluff_note = f" (called {last['opp_claim']} truthfully)"
        fw_note = f" [{last['opp_footwork']}]" if last.get("opp_footwork") else ""
        whiff_note = " (WHIFFED)" if last.get("opp_whiffed") else ""
        lines.append(
            f"Last exchange: {who} said \"{last['opp_taunt']}\" "
            f"and played {last['opp_move']}{fw_note}{bluff_note}{whiff_note}. {last['result']}"
        )
        lines.append("Fight so far (most recent last):")
        for h in view["history"][-15:]:
            r_tag = f" @{h['range']}" if h.get("range") else ""
            lines.append(
                f"  R{h['round']}E{h['exchange']}{r_tag}: you said \"{h['my_taunt']}\" "
                f"(called {h['my_claim'] or 'nothing'}), played {h['my_move']}; "
                f"{who} said \"{h['opp_taunt']}\" (called {h['opp_claim'] or 'nothing'}), "
                f"played {h['opp_move']}. {h['result']}"
            )
    else:
        lines.append("No exchanges yet. The bell just rang.")
    return "\n".join(lines)
