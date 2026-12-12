"""A card fight seen through a simple window, so the rest of the game (results, loot, the
aftermath line, the DM's aftermath) reads it without knowing the engine's insides. ``CardFight`` wraps the battle dict from ``engine``; ``describe`` turns its log into
the lines the story shows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.play.cards import engine as eng


@dataclass
class Seat:
    """One fighter, with the fields the rest of the game reads."""

    id: str
    name: str
    side: str  # "party" or "enemy" (the engine says "foe")
    hp: int
    max_hp: int
    threat: str | None
    out: str
    character_id: str | None
    attack_name: str
    description: str
    controlled: str

    @property
    def alive(self) -> bool:
        return self.hp > 0 and not self.out


class CardFight:
    kind = "cards"

    def __init__(self, battle: dict[str, Any]):
        self.battle = battle

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CardFight:
        return cls(d)

    def to_dict(self) -> dict[str, Any]:
        return self.battle

    @property
    def id(self) -> str:
        return self.battle["id"]

    @property
    def status(self) -> str:
        return self.battle["status"]

    @property
    def round(self) -> int:
        return self.battle["round"]

    @property
    def log(self) -> list[dict[str, Any]]:
        return self.battle["log"]

    @property
    def xp_total(self) -> int:
        return eng.xp_total(self.battle)

    @property
    def combatants(self) -> list[Seat]:
        return [
            Seat(
                id=f["id"],
                name=f["name"],
                side="party" if f["side"] == "party" else "enemy",
                hp=f["hp"],
                max_hp=f["max_hp"],
                threat=f.get("threat"),
                out=f.get("out") or "",
                character_id=f.get("character_id"),
                attack_name=f.get("attack_name", ""),
                description=f.get("description", ""),
                controlled=f.get("controlled", "ai"),
            )
            for f in self.battle["fighters"]
        ]

    def hero_of(self, character_id: str) -> dict[str, Any] | None:
        return next(
            (f for f in self.battle["fighters"] if f["side"] == "party" and f.get("character_id") == character_id),
            None,
        )


def is_cards(fight: Any) -> bool:
    return isinstance(fight, CardFight) or (isinstance(fight, dict) and fight.get("kind") == "cards")


STATUS_NAMES = {
    "poisoned": "poisoned",
    "burning": "burning",
    "frightened": "frightened",
    "blinded": "blinded",
    "prone": "knocked prone",
    "restrained": "restrained",
    "stunned": "stunned",
}


def describe(e: dict[str, Any]) -> str | None:
    """One line for the story, or None for bookkeeping nobody needs to read."""
    t = e["type"]
    if t == "card":
        on = f" on {e['target']}" if e.get("target") and e["target"] != e["actor"] else ""
        spent = f" ({e['spent']})" if e.get("spent") else ""
        return f"{e['actor']} plays {e['card']}{on}{spent}."
    if t == "hit":
        how = f" with {e['label']}" if e.get("label") and e.get("side") == "foe" else ""
        soaked = f" ({e['guarded']} blocked)" if e.get("guarded") else ""
        if not e.get("lost") and e.get("guarded"):
            return f"{e['actor']} hits {e['target']}{how}, but it's all blocked."
        return f"{e['actor']} hits {e['target']}{how} for {e['lost']}{soaked}."
    if t == "down":
        return f"{e['target']} falls." if e.get("side") == "foe" else f"{e['target']} goes down!"
    if t == "tick":
        if e["status"] == "price":
            return f"{e['target']} pays {e['amount']} HP."
        return f"{e['target']} loses {e['amount']} HP ({e.get('word') or e['status']})."
    if t == "detonate":
        return f"{e['actor']} sets off the {e.get('word') or STATUS_NAMES.get(e['status'], e['status'])} in {e['target']} ({e['stacks']} stacks)!"
    if t == "strip":
        return f"{e['actor']} tears away {e['target']}'s guard."
    if t == "shove":
        return f"{e['actor']} forces {e['target']} to the {e['row']} row."
    if t == "stance":
        return f"{e['actor']} shifts into {e['stance']}."
    if t == "vent":
        return f"{e['actor']} vents {e['heat']} Heat!"
    if t == "overheat":
        return f"{e['actor']} overheats!"
    if t == "creep":
        return f"Rot creeps from {e['actor']} onto {e['target']} ({e['stacks']})."
    if t == "rite":
        return f"{e['actor']}'s rite ({e['card']}) is complete!"
    if t == "glyph":
        return f"{e['actor']} inscribes {e['card']}."
    if t == "fate":
        return f"{e['actor']} spends a fate die ({e['pips']})."
    if t == "foresee":
        return f"{e['actor']} reads the omens ({e['n']} foretold)."
    if t == "shift":
        return f"{e['actor']} changes shape!"
    if t == "radiance":
        return f"{e['actor']} blazes with Radiance!"
    if t == "vanish":
        return f"{e['actor']} vanishes from sight."
    if t == "reaction":
        return f"{e['actor']}'s elements react: {e['reaction']}!"
    if t == "quarry":
        return f"{e['actor']} marks {e['target']} as their quarry."
    if t == "build":
        return f"{e['actor']} builds a {e['device']}."
    if t == "formation":
        return f"{e['actor']}'s banner-bearer steps up."
    if t == "summon":
        return f"{e['actor']} calls up {e['target']}."
    if t == "feed":
        return f"{e['actor']} feeds {e['target']} ({e['amount']})."
    if t == "sacrifice":
        return f"{e['actor']} sacrifices {e['target']}!"
    if t == "reform":
        return f"{e['target']} reforms."
    if t == "unbound":
        return f"{e['target']} crumbles as its master falls."
    if t == "spawn":
        return f"{e['target']} joins the fight beside {e['actor']}!"
    if t == "trait":
        return {"shieldbearer": f"{e['actor']} raises shields for its allies.",
                "enrage": f"{e['actor']} flies into a rage!",
                "undying": f"{e['actor']} rises again!",
                "warlord": f"{e['actor']} rallies the others."}.get(e.get("trait", ""))  # fmt: skip
    if t == "claimed":
        return f"Reckoning claims {e['target']} ({e['stacks']} marks)!"
    if t == "sly":
        return f"{e['actor']}'s {e['card']} plays itself!"
    if t == "create":
        return f"{e['actor']} readies {e['n']} {e['card']}{'s' if e['n'] != 1 else ''}."
    if t == "heal":
        return f"{e['target']} recovers {e['amount']} HP." if e.get("amount") else None
    if t == "belt":
        return f"{e['actor']} uses {e['item']}: {e['target']} recovers {e['amount']} HP."
    if t == "status":
        word = e.get("word") or STATUS_NAMES.get(e["status"], e["status"])
        return f"{e['target']} is {word}."
    if t == "afflict":
        word = e.get("word") or STATUS_NAMES.get(e["status"], e["status"])
        whom = e.get("target") or "everyone"
        return f"{e['actor']} uses {e.get('label') or 'a trick'}: {whom} is {word}."
    if t == "junk":
        return f"{e['actor']} entangles {e['target']} ({e['n']} Tangle cards in their deck)."
    if t == "charge":
        return f"{e['actor']} {e.get('label') or 'gathers itself'}..."
    if t == "foe_guard":
        return f"{e['actor']} braces ({e['amount']} Guard)."
    if t == "buff":
        return f"{e['actor']} grows stronger."
    if t == "passive":
        what = {"ward_start": f"{e['n']} Ward", "might_start": f"{e['n']} Might"}.get(e["kind"], "an edge")
        return f"{e['actor']} starts with {what} from {e['source']}."
    if t == "phase":
        return f"Bloodied, {e['actor']} fights harder!"
    if t == "stunned":
        return f"{e['actor']} is {e.get('word') or 'stunned'} and loses its move."
    if t == "cleanse":
        return f"{e['actor']} clears {e['target']} of {', '.join(e['gone'])}."
    if t == "shaken":
        return f"{e['actor']} wavers."
    if t == "timeout":
        return f"Time's up: the game plays the rest of {', '.join(e['heroes'])}'s turn."
    if t == "reinforcement":
        return f"{e['actor']} joins the fight on your side!"
    if t == "flee":
        return f"{e['actor']} flees."
    if t == "yield":
        return f"{e['actor']} throws down its weapon."
    if t == "flee_try":
        sign = "+" if e["bonus"] >= 0 else "-"
        result = "and gets away!" if e["ok"] else "but can't break away."
        return f"{e['actor']} runs for it: {e['roll']} {sign} {abs(e['bonus'])} vs {e['dc']}, {result}"
    if t == "demand":
        sign = "+" if e["bonus"] >= 0 else "-"
        result = "They surrender!" if e["ok"] else "They refuse, angrier than before."
        return f"{e['actor']} demands their surrender: {e['roll']} {sign} {abs(e['bonus'])} vs {e['dc']}. {result}"
    if t == "ambush":
        return "Ambush! They strike first." if e.get("by") == "foes" else "You catch them off guard!"
    if t == "stalemate":
        return "Neither side can finish it; your foes give up the field."
    return None
