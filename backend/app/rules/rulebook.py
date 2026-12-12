"""A world's rulebook: the curves the game's numbers come from (add-on "Free rein").

In an ordinary world every number comes from the code's tuned constants. In a free rein
world the world model writes its own rulebook at creation (app/worldgen/freerein.py):
how much a card of each cost may carry, what each effect is worth, how fast power grows
with level, and how tough and hard-hitting each kind of foe is. Code checks it (``check``:
bounds and order; app/rules/sim.py: fights simulated against the code's fun targets),
the model gets up to three rounds to revise, and whatever still fails falls back to the
code's numbers, with the player told.

While a world is open its rulebook is active (``use``; WorldRegistry.open sets it), and
the code reads its curves through ``num`` and the ``Tuned`` tables, so the rest of the
game needs no store to find them. With no rulebook, every value is the code's own.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

# Every number a rulebook may set: its code default and the bounds it must stay inside.
# The bounds are wide on purpose: the checker and the simulator judge the rest.
SPEC: dict[str, tuple[float, float, float]] = {
    # cards: what an Action cost buys at level 1, and how fast that grows
    "cards.budget.0": (3.0, 1.0, 8.0),
    "cards.budget.1": (6.0, 3.0, 14.0),
    "cards.budget.2": (13.0, 6.0, 28.0),
    "cards.budget.3": (21.0, 10.0, 45.0),
    "cards.level_growth": (0.2, 0.08, 0.4),
    "cards.area_factor": (1.8, 1.3, 3.0),
    "cards.allies_factor": (1.8, 1.3, 3.0),
    # what one point of each effect is worth on the card budget
    "price.damage": (1.0, 1.0, 1.0),  # the unit everything else is measured in
    "price.guard": (1.2, 0.6, 2.4),
    "price.ward": (1.5, 0.8, 3.0),
    "price.heal": (1.5, 0.8, 3.0),
    "price.might": (4.0, 2.0, 8.0),
    "price.draw": (3.5, 1.5, 7.0),
    "price.action": (5.0, 2.5, 10.0),
    "price.cleanse": (3.0, 1.0, 6.0),
    # foes at level 1, before the party's size and health are counted
    "foes.minion.hp": (12, 5, 30),
    "foes.minion.hit": (4, 2, 9),
    "foes.standard.hp": (22, 10, 55),
    "foes.standard.hit": (7, 3, 14),
    "foes.elite.hp": (70, 30, 160),
    "foes.elite.hit": (11, 5, 22),
    "foes.boss.hp": (130, 60, 320),
    "foes.boss.hit": (14, 7, 30),
    # gear: how much each rarity step adds, and how often each rarity drops (weights)
    "rarity.step": (0.10, 0.05, 0.25),
    "loot.common": (60, 20, 90),
    "loot.uncommon": (25, 5, 50),
    "loot.rare": (10, 2, 30),
    "loot.epic": (4, 0.5, 15),
    "loot.legendary": (1, 0.1, 5),
    # the economy: every price, and the gold foes carry
    "economy.prices": (1.0, 0.5, 2.0),
    "economy.gold": (1.0, 0.5, 2.0),
}
AFFORD = (0.6, 1.6)  # prices / gold: gear stays about as many fights away as the standard
DEFAULTS: dict[str, float] = {k: v[0] for k, v in SPEC.items()}
# Numbers that must rise in this order (a costlier card carries more, a boss outlasts an elite).
FALLING: list[tuple[str, ...]] = [  # numbers that must fall in this order (rarer drops less)
    ("loot.common", "loot.uncommon", "loot.rare", "loot.epic", "loot.legendary"),
]
ORDERED: list[tuple[str, ...]] = [
    ("cards.budget.0", "cards.budget.1", "cards.budget.2", "cards.budget.3"),
    ("foes.minion.hp", "foes.standard.hp", "foes.elite.hp", "foes.boss.hp"),
    ("foes.minion.hit", "foes.standard.hit", "foes.elite.hit", "foes.boss.hit"),
]

ACTIVE: ContextVar[dict[str, Any] | None] = ContextVar("rulebook", default=None)


def num(key: str) -> float:
    """The active world's value for this curve, or the code's own."""
    book = ACTIVE.get()
    if book:
        v = (book.get("numbers") or {}).get(key)
        if v is not None:
            return float(v)
    return DEFAULTS[key]


def foe_scale(name: str) -> tuple[float, float]:
    """A free rein foe's own (HP, blow) against its threat's curve; (1, 1) otherwise."""
    book = ACTIVE.get()
    f = ((book or {}).get("foes") or {}).get((name or "").strip().lower())
    return (float(f["hp"]), float(f["hit"])) if f else (1.0, 1.0)


def foe_traits(name: str) -> list[str] | None:
    """A free rein foe's own traits (cards/traits.py), if the world's model named any."""
    book = ACTIVE.get()
    f = ((book or {}).get("foes") or {}).get((name or "").strip().lower())
    return list(f["traits"]) if f and f.get("traits") is not None else None


def activate(book: dict[str, Any] | None) -> None:
    ACTIVE.set(book if book and book.get("numbers") else None)


@contextmanager
def use(book: dict[str, Any] | None) -> Iterator[None]:
    token = ACTIVE.set(book if book and book.get("numbers") else None)
    try:
        yield
    finally:
        ACTIVE.reset(token)


class Tuned(dict):
    """A table of the code's constants that answers with the active rulebook's numbers
    (``prefix`` + key), so existing ``TABLE[key]`` lookups pick up a world's own curves."""

    def __init__(self, prefix: str, data: dict[Any, Any]):
        super().__init__(data)
        self.prefix = prefix

    def __getitem__(self, key: Any) -> Any:
        base = super().__getitem__(key)
        if isinstance(base, dict):
            return Tuned(f"{self.prefix}{key}.", base)
        full = f"{self.prefix}{key}"
        if full in SPEC and ACTIVE.get():
            v = num(full)
            return type(base)(round(v)) if isinstance(base, int) else v
        return base

    def get(self, key: Any, default: Any = None) -> Any:
        return self[key] if key in self else default


# ---- checking a rulebook -------------------------------------------------------------------


def check(numbers: dict[str, Any]) -> tuple[dict[str, float], list[str], list[str]]:
    """Keep a drafted rulebook inside the bounds and in order. Returns (numbers, notes,
    keys that fell back to the code's value)."""
    out: dict[str, float] = {}
    notes: list[str] = []
    fell: list[str] = []
    for key, (default, lo, hi) in SPEC.items():
        raw = numbers.get(key)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            out[key] = default
            fell.append(key)
            notes.append(f"{key}: missing, the standard {default} is used")
            continue
        if not lo <= v <= hi:
            out[key] = default
            fell.append(key)
            notes.append(f"{key}: {v:g} is outside {lo:g}-{hi:g}, the standard {default:g} is used")
            continue
        out[key] = round(v, 3)
    for chain in ORDERED:
        for a, b in zip(chain, chain[1:]):
            if out[b] <= out[a]:
                for k in chain:
                    if out[k] != DEFAULTS[k]:
                        fell.append(k)
                    out[k] = DEFAULTS[k]
                notes.append(f"{' < '.join(c.split('.')[-2] + '.' + c.split('.')[-1] for c in chain)} must rise: "
                             "the standard numbers are used for that row")  # fmt: skip
                break
    for chain in FALLING:
        if any(out[b] >= out[a] for a, b in zip(chain, chain[1:])):
            for k in chain:
                if out[k] != DEFAULTS[k]:
                    fell.append(k)
                out[k] = DEFAULTS[k]
            notes.append("rarer gear must drop less often: the standard drop odds are used")
    ratio = out["economy.prices"] / out["economy.gold"]
    if not AFFORD[0] <= ratio <= AFFORD[1]:
        for k in ("economy.prices", "economy.gold"):
            if out[k] != DEFAULTS[k]:
                fell.append(k)
            out[k] = DEFAULTS[k]
        notes.append(f"prices x{numbers.get('economy.prices')} against gold x{numbers.get('economy.gold')} would make gear "
                     f"{'far out of reach' if ratio > 1 else 'nearly free'}: the standard economy is used")  # fmt: skip
    return out, notes, sorted(set(fell))


def standard() -> dict[str, Any]:
    """A rulebook that is all the code's numbers (the full fallback)."""
    return {"numbers": dict(DEFAULTS), "source": "standard"}
