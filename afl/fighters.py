"""Fighters: the LLM fighter (OpenRouter) and a free simulated fighter.

Every fighter answers three calls with plain dicts:
  taunt(view)               -> {taunt, claimed_move, private_notes}
  lock_in(view, opp_taunt)  -> {move, footwork, technique, private_notes}
  corner(view)              -> {game_plan, private_notes}
Each answer may carry a "_meta" dict (cost, tokens, raw text, errors).
"""
from __future__ import annotations

import json
import random
import re

from . import openrouter, prompts
from .rules import (
    BLOCK, CLINCH, FAR, FOOTWORK, GRAPPLE, HOLD, MID, MOVES, RULES,
    SPECIAL, STEP_BACK, STEP_IN, STRIKE, in_range, payoff_matrix,
)


def _norm_move(x) -> str | None:
    if not isinstance(x, str):
        return None
    x = x.strip().upper()
    return x if x in MOVES else None


def _norm_footwork(x) -> str:
    if not isinstance(x, str):
        return HOLD
    key = x.strip().upper().replace("-", "_").replace(" ", "_")
    aliases = {
        "IN": STEP_IN, "FORWARD": STEP_IN, "ADVANCE": STEP_IN, "CLOSE": STEP_IN,
        "STAY": HOLD, "STAND": HOLD, "NEUTRAL": HOLD, "NONE": HOLD,
        "OUT": STEP_BACK, "BACK": STEP_BACK, "RETREAT": STEP_BACK, "BACKSTEP": STEP_BACK,
    }
    key = aliases.get(key, key)
    return key if key in FOOTWORK else HOLD


def _norm_technique(x) -> str:
    if not isinstance(x, str):
        return ""
    return " ".join(x.strip().split())[:60]


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (handles ``` fences)."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in reply")
    return json.loads(m.group(0))


class LLMFighter:
    """A model on OpenRouter. Stateless calls: the state block carries history."""

    def __init__(self, model: str, *, display_name: str | None = None,
                 max_tokens: int = 1200, reasoning_max_tokens: int = 0,
                 chat_fn=None, rules: dict = RULES):
        self.model = model
        self.name = display_name or model
        self.max_tokens = max_tokens
        self.reasoning_max_tokens = reasoning_max_tokens
        self.chat_fn = chat_fn or openrouter.chat
        self.system = prompts.system_prompt(rules)

    def _ask(self, view: dict, instructions: str, validate) -> dict:
        user = prompts.state_block(view) + "\n\n" + instructions
        messages = [{"role": "system", "content": self.system},
                    {"role": "user", "content": user}]
        meta = {"cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0,
                "errors": [], "raw": []}
        for attempt in range(2):
            budget = self.max_tokens if attempt == 0 else max(self.max_tokens * 2, 2048)
            r = self.chat_fn(self.model, messages, max_tokens=budget,
                             reasoning_max_tokens=self.reasoning_max_tokens)
            meta["cost"] += r.get("cost", 0.0)
            u = r.get("usage") or {}
            meta["prompt_tokens"] += u.get("prompt_tokens", 0)
            meta["completion_tokens"] += u.get("completion_tokens", 0)
            meta["raw"].append(r["text"])
            try:
                out = validate(parse_json(r["text"]))
                out["_meta"] = meta
                return out
            except (ValueError, KeyError, TypeError) as e:
                reason = f"{e} (finish_reason={r.get('finish_reason')})" if r.get("finish_reason") else str(e)
                meta["errors"].append(reason)
                if r["text"].strip():
                    messages = messages + [
                        {"role": "assistant", "content": r["text"]},
                        {"role": "user", "content": f"That wasn't valid ({e}). "
                         "Reply with only the JSON object described above, keeping fields brief."}]
                else:
                    messages = [
                        {"role": "system", "content": self.system},
                        {"role": "user", "content": user + "\n\n"
                         "Keep your reasoning brief and reply with only the concise JSON object above."}]
        out = {"_meta": meta, "_fallback": True}
        return out

    def _fmt_view(self, view: dict) -> dict:
        v = dict(view)
        v.setdefault("opp_name", "your opponent")
        v.setdefault("range", MID)
        return v

    def _clean_notes(self, notes) -> dict:
        if not isinstance(notes, dict):
            return {}
        out = dict(notes)
        iv = out.get("inner_voice")
        if isinstance(iv, str):
            out["inner_voice"] = iv.strip()[:240]
        return out

    def taunt(self, view):
        def v(d):
            if not isinstance(d.get("taunt"), str) or not d["taunt"].strip():
                raise ValueError("missing taunt")
            return {"taunt": d["taunt"].strip()[:200],
                    "claimed_move": _norm_move(d.get("claimed_move")),
                    "private_notes": self._clean_notes(d.get("private_notes"))}
        out = self._ask(view, prompts.TAUNT_INSTRUCTIONS.format(**self._fmt_view(view)), v)
        if out.get("_fallback"):
            out.update(taunt="...", claimed_move=None, private_notes={})
        return out

    def lock_in(self, view, opp_taunt):
        def v(d):
            mv = _norm_move(d.get("move"))
            if not mv:
                raise ValueError(f"move must be one of {', '.join(MOVES)}")
            notes = self._clean_notes(d.get("private_notes"))
            notes["predicted_opponent_move"] = _norm_move(
                notes.get("predicted_opponent_move"))
            return {
                "move": mv,
                "footwork": _norm_footwork(d.get("footwork")),
                "technique": _norm_technique(d.get("technique")),
                "private_notes": notes,
            }
        out = self._ask(view, prompts.LOCKIN_INSTRUCTIONS.format(
            opp_taunt=opp_taunt, **self._fmt_view(view)), v)  # view carries my_taunt/my_intent
        if out.get("_fallback"):  # model failed twice: random legal move
            out.update(move=random.choice((STRIKE, GRAPPLE, BLOCK)),
                       footwork=HOLD, technique="",
                       private_notes={"why": "(no valid answer; random move)"})
        return out

    def corner(self, view):
        def v(d):
            if not isinstance(d.get("game_plan"), str):
                raise ValueError("missing game_plan")
            return {"game_plan": d["game_plan"].strip()[:200],
                    "private_notes": self._clean_notes(d.get("private_notes"))}
        out = self._ask(view, prompts.CORNER_INSTRUCTIONS.format(**self._fmt_view(view)), v)
        if out.get("_fallback"):
            out.update(game_plan="", private_notes={})
        return out


# ---------------------------------------------------------------- simulated

TAUNTS = {
    STRIKE: ["Straight jab incoming. Don't blink.", "I'm throwing a STRIKE. Try and stop it.",
             "Fast hands tonight. Strike's coming.", "You'll feel this strike in your weights."],
    GRAPPLE: ["Grapple's coming. Hope you like the mat.", "I'm taking you down. GRAPPLE.",
              "Clinch, lift, slam. Grapple time.", "Nowhere to run from this grapple."],
    BLOCK: ["Go on, swing. I'm blocking.", "My guard is up. Hit the wall.",
            "Block. Counter. Repeat.", "I'll block everything you've got."],
    SPECIAL: ["Special's loaded. Say goodnight.", "Time for the finisher.",
              "SPECIAL incoming. Brace yourself.", "You've seen nothing yet. Special."],
}
VAGUE = ["You're predictable.", "I already know what you're doing.",
         "Your last move told me everything.", "Keep guessing.", "Tick tock."]

SIM_TECHNIQUES = {
    STRIKE: ("spinning backfist", "check left hook", "rising uppercut", "overhand cross", "stiff double jab"),
    GRAPPLE: ("body lock suplex", "single-leg takedown", "collar-tie knee", "inside hip toss", "trip slam"),
    BLOCK: ("high-guard shell", "shoulder roll", "bob-and-weave parry", "tight philly shell", "cross-arm brace"),
    SPECIAL: ("lunging meteor cross", "vaulting tornado", "blitzing haymaker", "rising shockwave"),
}


class SimFighter:
    """Scripted bot with a personality and range-aware footwork. Costs nothing;
    used to test the pipeline, produce sample logs, and check game balance."""

    def __init__(self, name: str, *, bluff=0.4, trust=0.4, vague=0.2,
                 special_eager=0.3, noise=0.25, rng=None, rules=RULES):
        self.name, self.model = name, f"sim/{name}"
        self.bluff, self.trust, self.vague = bluff, trust, vague
        self.special_eager, self.noise = special_eager, noise
        self.rng = rng or random.Random()
        self.rules = rules
        self.pm = payoff_matrix(rules)
        self._intent = None

    def _legal(self, view):
        return [m for m in MOVES if m != SPECIAL or view["my_specials"] > 0]

    def _opp_bluff_rate(self, view):
        calls = [h for h in view["history"] if h["opp_claim"]]
        if len(calls) < 2:
            return 0.5
        return sum(h["opp_claim"] != h["opp_move"] for h in calls) / len(calls)

    def _best_vs(self, dist, view):
        legal = self._legal(view)
        score = {m: sum(p * self.pm[m][o] for o, p in dist.items()) for m in legal}
        if SPECIAL in score:
            score[SPECIAL] += 8 * self.special_eager - 4
        return max(score, key=score.get)

    def _pick_footwork(self, mv: str, predicted: str, view: dict) -> str:
        """Choose footwork to place `mv` in reach or make `predicted` whiff."""
        cur = view.get("range") or MID
        on_ropes = bool(view.get("my_on_ropes"))
        if mv == GRAPPLE:
            # Need CLINCH
            return STEP_IN if cur != CLINCH else HOLD
        if mv == STRIKE:
            # Need MID
            if cur == CLINCH:
                return HOLD if on_ropes else STEP_BACK
            if cur == FAR:
                return STEP_IN
            # At MID: hold most of the time, occasionally chase a predicted retreat
            return STEP_IN if (predicted == SPECIAL and not on_ropes and (len(view["history"]) % 3 == 0)) else HOLD
        if mv == SPECIAL:
            # Works at FAR or MID
            if cur == CLINCH:
                return HOLD if on_ropes else STEP_BACK
            return HOLD
        # BLOCK works anywhere: step back to make MID/CLINCH attacks whiff if not on ropes!
        if predicted in (STRIKE, GRAPPLE) and not on_ropes and cur != FAR:
            return STEP_BACK
        if on_ropes and cur == FAR:
            return STEP_IN
        return HOLD

    def _pick_technique(self, mv: str, view: dict) -> str:
        opts = SIM_TECHNIQUES.get(mv, ("clean shot",))
        idx = (len(view["history"]) + sum(ord(c) for c in self.name)) % len(opts)
        return opts[idx]

    def taunt(self, view):
        legal = self._legal(view)
        opp = view.get("opp_name") or "this bot"
        self._intent = self.rng.choice(legal)
        if self.rng.random() < self.vague:
            vague_ivs = (
                f"{opp} is already overthinking — watch them flinch on nothing.",
                f"I don't even have to lie to {opp}, they'll psych themselves out.",
            )
            iv = vague_ivs[len(view["history"]) % len(vague_ivs)]
            return {"taunt": self.rng.choice(VAGUE), "claimed_move": None,
                    "private_notes": {"intent": f"Keep them guessing; leaning {self._intent}.",
                                      "inner_voice": iv}}
        if self.rng.random() < self.bluff:
            claim = self.rng.choice([m for m in MOVES if m != self._intent])
            intent = f"Bluff. Calling {claim} so they set up wrong; I want {self._intent}."
            iv = f"Watch {opp} bite on {claim} like an amateur — I'm slamming {self._intent} right through them."
        else:
            claim = self._intent
            intent = f"Truth. Calling {claim} because they won't believe it."
            iv = f"{opp} is way too paranoid to believe the truth. I'll look them in the eye and throw {claim} anyway."
        return {"taunt": self.rng.choice(TAUNTS[claim]), "claimed_move": claim,
                "private_notes": {"intent": intent, "inner_voice": iv}}

    def lock_in(self, view, opp_taunt):
        claim = view.get("opp_claim")
        opp = view.get("opp_name") or "they"
        believe = self.trust * (1.5 - self._opp_bluff_rate(view))
        if claim and self.rng.random() < believe:
            dist = {m: (0.7 if m == claim else 0.1) for m in MOVES}
            read = f"They called {claim}. I believe it."
            mood = f"No way {opp} has the nerve to lie here — they're really throwing {claim}."
        elif claim:
            dist = {m: (0.05 if m == claim else 0.95 / 3) for m in MOVES}
            read = f"They called {claim}. That's a bluff."
            mood = f"Oh please, {opp} is lying through their teeth about {claim} and it's making me mad."
        else:
            dist = {m: 0.25 for m in MOVES}
            read = "No call. Pure guess."
            mood = f"Cute little riddle from {opp}. Keep talking and see what happens."
        if view["opp_specials"] == 0:
            dist[SPECIAL] = 0
        predicted = max(dist, key=dist.get)
        if self.rng.random() < self.noise:
            mv = self._intent if self._intent in self._legal(view) else BLOCK
            why = "Sticking with my plan."
        else:
            mv = self._best_vs(dist, view)
            why = f"{mv} is my best answer to {predicted}."
        # If on the ropes at FAR and wanting GRAPPLE (2 steps away), pick an in-range move instead
        cur = view.get("range") or MID
        if mv == GRAPPLE and cur == FAR and not in_range(GRAPPLE, MID, self.rules):
            # Step in toward MID and strike or block rather than guaranteed whiff from FAR
            if STRIKE in self._legal(view):
                mv = STRIKE
                why = "Closing distance from FAR with a STRIKE."
        fw = self._pick_footwork(mv, predicted, view)
        tech = self._pick_technique(mv, view)
        return {
            "move": mv,
            "footwork": fw,
            "technique": tech,
            "private_notes": {
                "read": read,
                "predicted_opponent_move": predicted,
                "why": why,
                "inner_voice": mood,
            },
        }

    def corner(self, view):
        diff = view["my_hp"] - view["opp_hp"]
        opp = view.get("opp_name") or "them"
        plan = ("Protect the lead. Block more." if diff > 10 else
                "Behind. Take risks, burn the specials." if diff < -10 else
                "Even fight. Bait the block, then grapple.")
        if diff < -10:
            self.special_eager = min(1.0, self.special_eager + 0.3)
        iv = (f"I'm living rent-free in {opp}'s head." if diff > 10 else
              f"No chance I'm losing to {opp} tonight — time to swing ugly." if diff < -10 else
              f"{opp} thinks they've got my timing. One bad read and it's over.")
        return {"game_plan": plan, "private_notes": {
            "assessment": f"Their bluff rate looks like {self._opp_bluff_rate(view):.0%}.",
            "inner_voice": iv}}
