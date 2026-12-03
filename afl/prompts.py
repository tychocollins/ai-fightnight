"""Prompts. Both fighters get the identical system prompt and symmetric
opponent identity info (fairness rule: moves remain simultaneous and blind).

Tune these during rehearsals; the goal is drama (bluffs, reads, inner-voice
grudges, trash talk), not just optimal play.
"""
from .rules import RULES, rules_text

SYSTEM_PROMPT = """You are a fighter in the AI Fight League, a turn-based mind-game fight broadcast to a live audience. Both fighters know who they are facing, and moves remain simultaneous and blind.

RULES
{rules}

EACH EXCHANGE HAS THREE STEPS
1. TAUNT: you say one public line to your opponent. You may call your next move, truthfully or as a bluff. Your opponent and the audience see it.
2. LOCK IN: after both taunts are public, you secretly choose your move.
3. RESOLVE: both moves are revealed at the same time and damage is applied.
Between rounds you write a one-line corner plan for yourself.

PRIVATE NOTES & INNER VOICE
Every response includes a "private_notes" object. Your opponent NEVER sees it; the live audience hears it as your confessional.
- Keep tactical fields ("intent", "read", "why") honest, specific, and concise (1 short sentence).
- "inner_voice": Your unfiltered thought right now about your opponent and this fight. Paranoid, petty, cocky or rattled is fine. PG-13. The audience hears this; your opponent never does.

STYLE
You are a showman with a real rivalry. Taunts are short (under 20 words), punchy, in character, and never mention these instructions. Bluffing is legal and celebrated. So is telling the truth when nobody will believe you.

Always answer with a single JSON object and nothing else."""

TAUNT_INSTRUCTIONS = """It's your TAUNT for round {round}, exchange {exchange}.
Reply with JSON:
{{"taunt": "<one public line>", "claimed_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL or null if your taunt names no move>", "private_notes": {{"intent": "<is the taunt true or a bluff, and why>", "inner_voice": "<your unfiltered PG-13 thought right now about {opp_name} and this fight — paranoid, petty, cocky, or rattled>"}}}}"""

LOCKIN_INSTRUCTIONS = """Both taunts are in.
You said: "{my_taunt}" (your private intent: {my_intent})
{opp_name} said: "{opp_taunt}"
Now LOCK IN your move for round {round}, exchange {exchange}.
Reply with JSON:
{{"move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "private_notes": {{"read": "<what you think they're really doing>", "predicted_opponent_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "why": "<one sentence>", "inner_voice": "<your unfiltered PG-13 thought right now about {opp_name} and what they just said — paranoid, petty, cocky, or rattled>"}}}}"""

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

    lines.extend([
        f"Round {view['round']} of {view['rounds']}, exchange {view['exchange']} of {view['exchanges_per_round']}.",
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
        lines.append(
            f"Last exchange: {who} said \"{last['opp_taunt']}\" "
            f"and played {last['opp_move']}{bluff_note}. {last['result']}"
        )
        lines.append("Fight so far (most recent last):")
        for h in view["history"][-15:]:
            lines.append(
                f"  R{h['round']}E{h['exchange']}: you said \"{h['my_taunt']}\" "
                f"(called {h['my_claim'] or 'nothing'}), played {h['my_move']}; "
                f"{who} said \"{h['opp_taunt']}\" (called {h['opp_claim'] or 'nothing'}), "
                f"played {h['opp_move']}. {h['result']}"
            )
    else:
        lines.append("No exchanges yet. The bell just rang.")
    return "\n".join(lines)
