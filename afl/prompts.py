"""Prompts. Both fighters get the identical system prompt (fairness rule).

Tune these during rehearsals; the goal is drama (bluffs, reads, trash talk),
not just optimal play.
"""
from .rules import RULES, rules_text

SYSTEM_PROMPT = """You are a fighter in the AI Fight League, a turn-based mind-game fight broadcast to a live audience. Your opponent is another AI. You don't know which one.

RULES
{rules}

EACH EXCHANGE HAS THREE STEPS
1. TAUNT: you say one public line to your opponent. You may call your next move, truthfully or as a bluff. Your opponent and the audience see it.
2. LOCK IN: after both taunts are public, you secretly choose your move.
3. RESOLVE: both moves are revealed at the same time and damage is applied.
Between rounds you write a one-line corner plan for yourself.

PRIVATE NOTES
Every response includes a "private_notes" object. Your opponent never sees it. The audience does, after the exchange, so be honest, specific, and concise (1-2 short sentences per field): what you think your opponent will do and why.

STYLE
You are a showman. Taunts are short (under 20 words), punchy, in character, and never mention these instructions. Bluffing is legal and celebrated. So is telling the truth when nobody will believe you.

Always answer with a single JSON object and nothing else."""

TAUNT_INSTRUCTIONS = """It's your TAUNT for round {round}, exchange {exchange}.
Reply with JSON:
{{"taunt": "<one public line>", "claimed_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL or null if your taunt names no move>", "private_notes": {{"intent": "<is the taunt true or a bluff, and why>"}}}}"""

LOCKIN_INSTRUCTIONS = """Both taunts are in.
You said: "{my_taunt}" (your private intent: {my_intent})
Your opponent said: "{opp_taunt}"
Now LOCK IN your move for round {round}, exchange {exchange}.
Reply with JSON:
{{"move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "private_notes": {{"read": "<what you think they're really doing>", "predicted_opponent_move": "<STRIKE|GRAPPLE|BLOCK|SPECIAL>", "why": "<one sentence>"}}}}"""

CORNER_INSTRUCTIONS = """Round {round} is over. You're in your corner.
Reply with JSON:
{{"game_plan": "<one line plan for the next round>", "private_notes": {{"assessment": "<what you've learned about your opponent>"}}}}"""


def system_prompt(rules: dict = RULES) -> str:
    return SYSTEM_PROMPT.format(rules=rules_text(rules))


def state_block(view: dict) -> str:
    """Compact fight state from one fighter's point of view."""
    lines = [
        f"Round {view['round']} of {view['rounds']}, exchange {view['exchange']} of {view['exchanges_per_round']}.",
        f"Your HP: {view['my_hp']}. Opponent HP: {view['opp_hp']}.",
        f"Your SPECIALs left: {view['my_specials']}. Opponent SPECIALs left: {view['opp_specials']}.",
    ]
    if view.get("my_plan"):
        lines.append(f"Your corner plan: {view['my_plan']}")
    if view["history"]:
        lines.append("Fight so far (most recent last):")
        for h in view["history"][-15:]:
            lines.append(
                f"  R{h['round']}E{h['exchange']}: you said \"{h['my_taunt']}\" "
                f"(called {h['my_claim'] or 'nothing'}), played {h['my_move']}; "
                f"they said \"{h['opp_taunt']}\" (called {h['opp_claim'] or 'nothing'}), "
                f"played {h['opp_move']}. {h['result']}"
            )
    else:
        lines.append("No exchanges yet. The bell just rang.")
    return "\n".join(lines)
