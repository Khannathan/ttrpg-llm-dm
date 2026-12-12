"""Constructs: build up to 3 devices that work by themselves at the end of each of your
turns, for 6 turns: Turrets shoot a foe, Bulwarks raise your Guard.
Upgrade cards make every device stronger; Overcharge makes them all work now."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd

SLOTS = 3
LIFE = 4.5  # turns a device is expected to work (some are replaced before they wear out)
WEAR = 6  # turns a device works before it wears out
SHARE = 0.55  # per turn of work, of the same effect played now
KINDS = {"turret": "Turret", "bulwark": "Bulwark"}


def _work(battle, rng, h, d) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    n = int(d["power"])
    if d["kind"] == "turret":
        foes = eng.foes(battle)
        if foes:
            eng._hit(battle, h, rng.choice(foes), n, attack=False, label=KINDS["turret"])
    else:
        h["guard"] = min(h["guard"] + n, eng.DEFENSE_CAP * h["max_hp"])


def _build(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    devices = gm.state(h).setdefault("devices", [])
    if len(devices) >= _slots(h):
        devices.pop(0)
    devices.append({"kind": e.get("kind", "turret"), "power": int(e.get("amount", 1)) + (1 if gm.twist(h) == "self-repair" else 0),
                    "turns": WEAR})
    eng._log(battle, "build", actor=h["name"], device=KINDS[e.get("kind", "turret")])


def _upgrade(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    for d in gm.state(h).get("devices", []):
        d["power"] = int(d["power"]) + int(e.get("n", 1))


def _slots(h: dict[str, Any]) -> int:
    return SLOTS + (1 if gm.twist(h) == "fourth" else 0)


def _overcharge(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    if gm.twist(h) == "chain-reaction":
        from app.play.cards import engine as eng

        eng._draw(h, 1, rng, battle)
    for d in list(gm.state(h).get("devices", [])):
        if battle["status"] == "active":
            _work(battle, rng, h, d)


def _build_text(e: dict[str, Any]) -> str:
    what = f"deals {e.get('amount', 1)} damage to a random foe" if e.get("kind") == "turret" else f"gives you {e.get('amount', 1)} Guard"
    return f"Build a {KINDS[e.get('kind', 'turret')]}: at the end of each of your next {WEAR} turns it {what}."


EFFECTS = {
    "build": gm.Effect(lambda e, lv: SHARE * LIFE * int(e.get("amount", 1)) * (1.0 if e.get("kind") == "turret" else 0.8), _build_text, _build),
    "upgrade": gm.Effect(lambda e, lv: 0.5 * 1.5 * LIFE * int(e.get("n", 1)),
                         lambda e: f"Every device you've built gets +{e.get('n', 1)}.", _upgrade),
    "overcharge": gm.Effect(lambda e, lv: 4.0 * p(lv), lambda e: "Overcharge: every device works once now.", _overcharge),
}  # fmt: skip

G = "constructs"
T = maker(G)


def turret(s: float = 1.0) -> dict[str, Any]:
    return {"do": "build", "kind": "turret", "amount": S(s)}


def bulwark(s: float = 1.0) -> dict[str, Any]:
    return {"do": "build", "kind": "bulwark", "amount": S(s)}


OVER = {"do": "overcharge"}

RECIPES = [
    T("deploy-turret", "Deploy Turret", "technique", 1, "self", [turret()], lane="turrets"),
    T("deploy-bulwark", "Deploy Bulwark", "technique", 1, "self", [bulwark()], lane="shields"),
    T("wrench-strike", "Wrench Strike", "attack", 1, "foe", [dmg(0.7), {"do": "upgrade", "n": S(0.2)}], lane="overcharge"),
    T("quick-build", "Quick Build", "technique", 0, "self", [turret(0.7)], ("fade",), lane="turrets"),
    T("tune-up", "Tune-Up", "gambit", 1, "self", [{"do": "upgrade", "n": S(0.5)}, draw(1)], lane="overcharge"),
    T("plating", "Plating", "guard", 1, "self", [grd(0.6), bulwark(0.4)], lane="shields"),
    T("power-surge", "Power Surge", "gambit", 1, "self", [OVER, grd(0.3)], lane="overcharge"),
    T("ballista", "Ballista", "technique", 2, "self", [turret()], rarity="uncommon", lane="turrets"),
    T("bastion", "Bastion", "technique", 2, "self", [bulwark(), grd(0.3)], rarity="uncommon", lane="shields"),
    T("overclock", "Overclock", "gambit", 1, "self", [OVER, {"do": "upgrade", "n": S(0.2)}], rarity="uncommon", lane="overcharge"),
    T("salvage-shot", "Salvage Shot", "attack", 1, "foe", [dmg(0.5, scale={"of": "devices", "per": S(0.3)})], rarity="uncommon", lane="turrets"),
    T("reinforce", "Reinforce", "guard", 1, "self", [grd(0.5, scale={"of": "devices", "per": S(0.3)})], rarity="uncommon", lane="shields"),
    T("siege-engine", "Siege Engine", "technique", 2, "self", [turret(), {"do": "upgrade", "n": S(0.2)}], rarity="rare", lane="turrets"),
    T("full-power", "Full Power", "gambit", 1, "self", [OVER, OVER], ("fade",), rarity="rare", lane="overcharge"),
    T("fortress-protocol", "Fortress Protocol", "technique", 2, "self", [bulwark(), bulwark(0.6)], rarity="rare", lane="shields"),
]  # fmt: skip


class Constructs(gm.Gimmick):
    id = G
    name = "Constructs"
    resource = "Devices"
    blurb = ("Build up to 3 devices (a 4th replaces the oldest). Each works by itself at the end of each of your "
             f"next {WEAR} turns: Turrets shoot a random foe, Bulwarks raise your Guard. Upgrade and Overcharge them.")  # fmt: skip
    widget = "slots"
    roles = ("caster", "support", "hybrid")
    lanes = {"turrets": "Shoot from afar", "shields": "Hide behind your works", "overcharge": "Push them past their limits"}
    twists = {"fourth": "A fourth device slot", "self-repair": "Devices start with +1", "chain-reaction": "Overcharge also draws a card"}
    starters = ("constructs.deploy-turret", "constructs.deploy-bulwark")
    effects = EFFECTS
    scales = {"devices": ("device you've built", 2.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(devices=[])

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        devices = gm.state(h).get("devices", [])
        for d in list(devices):
            if battle["status"] == "active":
                _work(battle, rng, h, d)
            d["turns"] = int(d.get("turns", WEAR)) - 1
            if d["turns"] <= 0:  # worn out
                devices.remove(d)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return len(gm.state(h).get("devices", [])) if of == "devices" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "slots", "label": self.resource, "max": _slots(h),
                "slots": [{"name": KINDS[d["kind"]], "left": d["power"],
                           "text": f"{'damage' if d['kind'] == 'turret' else 'Guard'}, {d.get('turns', WEAR)} turns left"}
                          for d in gm.state(h).get("devices", [])]}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        dos = [e["do"] for e in card.get("effects", [])]
        n = len(gm.state(h).get("devices", []))
        if "build" in dos:
            return 6.0 - (4.0 if n >= SLOTS else 0.0)
        if "overcharge" in dos or "upgrade" in dos:
            return 3.0 * n - 5.0
        return 0.0


gm.register(Constructs())
