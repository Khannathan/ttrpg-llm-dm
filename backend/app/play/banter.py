"""Everyday companion lines from a code bank (rework stage 14).

Story scenes, camp talks and the big moments stay with the DM; the small talk after a fight,
on arriving somewhere or on a level gained comes from here, picked by event and mood, with
no model call. Lines may use {hero}, {name}, {foe} and {place}.
"""

from __future__ import annotations

import random
from typing import Any

from app.play import companion as comp

ODDS = {"win": 0.35, "boss": 1.0, "hurt": 0.6, "arrive": 0.5, "level": 1.0, "delve": 0.6}

WARM, COOL = "warm", "cool"
LINES: dict[str, dict[str, list[str]]] = {
    "win": {
        WARM: [
            "Nicely done, {hero}. I'd follow that sword arm anywhere.",
            "That's the way. Same again tomorrow?",
            "Not a scratch on you. Well, a few. Good ones.",
            "We make a fair team, you and I.",
            "Another lot down. I'm starting to enjoy this.",
        ],
        COOL: [
            "Done. Can we move on?",
            "We won. Don't expect me to cheer.",
            "Fine. That's over with.",
            "You'd have struggled without me, you know.",
        ],
    },
    "boss": {
        WARM: [
            "Did you see it fall? They'll sing about that one, {hero}.",
            "{foe}, beaten. I'll be telling this story for years.",
            "I wasn't sure we'd walk away from {foe}. Glad we did.",
        ],
        COOL: [
            "{foe} is dead. Let's hope it was worth the trouble.",
            "Lucky. Next time, think before you charge in.",
        ],
    },
    "hurt": {
        WARM: [
            "You're bleeding, {hero}. Sit down a moment, let me look.",
            "Easy now. We rest before the next one.",
        ],
        COOL: [
            "You look half dead. Maybe slow down.",
            "If you fall, I'm not carrying you.",
        ],
    },
    "arrive": {
        WARM: [
            "{place}. I could do with a warm meal.",
            "Ah, {place}. Let's see what they have for us.",
            "We made good time. {place} it is.",
        ],
        COOL: [
            "{place}. Try not to make enemies this time.",
            "So this is {place}. Charming.",
        ],
    },
    "level": {
        WARM: [
            "You're getting stronger, {hero}. I can see it.",
            "Look at you. Not the green thing I met.",
        ],
        COOL: [
            "Stronger, are we? We'll see.",
            "About time.",
        ],
    },
    "delve": {
        WARM: [
            "All the way to the bottom of {place}. Not many could say that.",
            "{place}, cleared. I'll remember this one.",
        ],
        COOL: [
            "Out of {place} at last. I hated every step.",
            "{place} is behind us. Good.",
        ],
    },
}


def line(c: dict[str, Any], event: str, rng: random.Random, **words: str) -> str:
    """An everyday line for this companion, by how they feel about the hero."""
    bank = LINES.get(event)
    if not bank:
        return ""
    approval = int(c.get("companion", {}).get("approval", 0))
    pool = bank[WARM] if approval >= -19 else bank[COOL]
    text = rng.choice(pool)
    fill = {"hero": "friend", "name": c.get("name", ""), "foe": "that thing", "place": "this place", **{k: v for k, v in words.items() if v}}
    return text.format(**fill)


def mood_word(c: dict[str, Any]) -> str:
    return comp.mood(int(c.get("companion", {}).get("approval", 0)))
