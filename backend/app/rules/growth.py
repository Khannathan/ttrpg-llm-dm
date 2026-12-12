"""Something new at every level, bigger steps every 5 (rework stage 9).

Each rank spans five levels. What each level brings, by its place in the rank:

    1st (levels 1, 6, 11 ...)  the big step: class features and abilities (ranks 1-10),
                               more Focus; past level 50 an ability is *mastered* instead
    2nd (2, 7, 12 ...)         a free card upgrade (+), spent from the deck screen
    3rd (3, 8, 13 ...)         a knack: a small, lasting fight bonus the player picks
    4th (4, 9, 14 ...)         another free card upgrade
    5th (5, 10, 15 ...)        a card the hero forges themselves (``cards.forge``)

Levels 51-100: the class has written nothing more (its data stops at rank 10), so code
carries it on. At each rank from 11 one ability is mastered (its cards hit 20% harder): the
one learned ten ranks before, else the strongest not yet mastered. At level 51 the subclass
reaches its second tier: every subclass ability is mastered at once. At level 96 the hero
gains their capstone card: their gimmick's strongest card, made at legendary strength,
priced by code like every other card. All of it is worked out from the sheet, so it is the
same every time it is asked and needs no model call.
"""

from __future__ import annotations

from typing import Any

from app.rules import levels as lv

MASTERY = 1.2  # a mastered ability's cards: every number this much higher
SUBCLASS_TIER_TWO = lv.first_level(11)  # level 51
CAPSTONE_LEVEL = lv.first_level(20)  # level 96
KNACK_MAX = 5  # picks of one knack
CAPSTONE_RARITY = "legendary"

# Knacks: (name, fight stat it adds to, amount per pick, words).
KNACKS: dict[str, dict[str, Any]] = {
    "hardened": {"name": "Hardened", "stat": "armor", "per": 0.01, "text": "Blows that land on you do 1% less."},
    "nimble": {"name": "Nimble", "stat": "evasion", "per": 0.01, "text": "1% more chance to slip a blow entirely."},
    "braced": {"name": "Braced", "stat": "brawn", "per": 0.01, "text": "Start each turn with Guard worth 1% more of your HP."},
    "mending": {"name": "Mending", "stat": "resolve", "per": 0.02, "text": "Healing you receive is 2% stronger."},
    "rallying": {"name": "Rallying", "stat": "presence", "per": 0.02, "text": "Allies fighting beside you hit 2% harder."},
    "stalwart": {"name": "Stalwart", "stat": "saves", "per": 1, "text": "+1 to every save against foes' statuses."},
}
ROLE_KNACKS = {  # what companions pick, in order
    "martial": ["hardened", "braced", "stalwart"],
    "skirmisher": ["nimble", "hardened", "stalwart"],
    "caster": ["stalwart", "nimble", "mending"],
    "support": ["rallying", "mending", "stalwart"],
    "hybrid": ["hardened", "stalwart", "nimble"],
}


def place(level: int) -> int:
    """0-4: where a level sits in its rank (0 = the rank's first level)."""
    return (max(1, int(level)) - 1) % lv.LEVELS_PER_RANK


def kind(level: int) -> str:
    """What a level brings: rank, upgrade, knack or forge (level 1 is the start)."""
    return ("rank", "upgrade", "knack", "upgrade", "forge")[place(level)]


def step(level: int, sheet: dict[str, Any] | None = None) -> dict[str, str]:
    """What reaching ``level`` brings, in words, for the level-up screen."""
    k = kind(level)
    text = {
        "rank": "A new rank: your class's next step and more Focus.",
        "upgrade": "A free card upgrade: pick a card to make its + version.",
        "knack": "A knack: pick a small fight bonus that stays with you.",
        "forge": "Forge a card of your own: describe it and the game builds it.",
    }[k]
    if k == "rank" and lv.rank(level) > lv.CLASS_RANKS:
        what = mastery_for(sheet or {}, lv.rank(level))
        text = "A new rank: " + (f"you master {what['name']} (its cards hit 20% harder)." if what else "your abilities grow.")
        if level == SUBCLASS_TIER_TWO and (sheet or {}).get("subclass"):
            text += f" Your path, the {(sheet or {})['subclass']['name']}, reaches its second tier: all its abilities are mastered."
    if level == CAPSTONE_LEVEL:
        text += " Your capstone card joins your deck."
    return {"kind": k, "text": text}


# ---- knacks ------------------------------------------------------------------------------


def knacks(sheet: dict[str, Any]) -> dict[str, int]:
    return {k: int(n) for k, n in (sheet.get("knacks") or {}).items() if k in KNACKS and n}


def knack_open(sheet: dict[str, Any], knack: str) -> bool:
    return knack in KNACKS and knacks(sheet).get(knack, 0) < KNACK_MAX


def auto_knack(sheet: dict[str, Any]) -> str:
    """A sensible pick for a companion: its role's knacks in turn, the first with room."""
    order = ROLE_KNACKS.get(sheet.get("class_role") or "martial", ROLE_KNACKS["martial"]) + list(KNACKS)
    have = knacks(sheet)
    room = [k for k in order if have.get(k, 0) < KNACK_MAX]
    return min(room, key=lambda k: (have.get(k, 0), room.index(k))) if room else ""


def take_knack(sheet: dict[str, Any], knack: str) -> dict[str, Any]:
    sheet.setdefault("knacks", {})
    sheet["knacks"][knack] = int(sheet["knacks"].get(knack, 0)) + 1
    return {"id": knack, **KNACKS[knack], "picks": sheet["knacks"][knack]}


def add_knacks(stats: dict[str, Any], sheet: dict[str, Any]) -> dict[str, Any]:
    """Fight stats with the hero's knacks on top (in place; returns them)."""
    for k, n in knacks(sheet).items():
        d = KNACKS[k]
        if d["stat"] == "saves":
            stats["saves"] = {a: int(v) + d["per"] * n for a, v in (stats.get("saves") or {}).items()}
        else:
            stats[d["stat"]] = round(float(stats.get(d["stat"], 0)) + d["per"] * n, 3)
    return stats


def knack_list(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    have = knacks(sheet)
    return [{"id": k, **d, "picks": have.get(k, 0), "max": KNACK_MAX} for k, d in KNACKS.items()]


# ---- free upgrades -----------------------------------------------------------------------


def upgrades_earned(level: int) -> int:
    """Free card upgrades levels 2..``level`` have given (two a rank)."""
    return sum(1 for L in range(2, max(1, int(level)) + 1) if kind(L) == "upgrade")


def upgrades_owed(sheet: dict[str, Any]) -> int:
    used = int((sheet.get("deck") or {}).get("free_upgrades_used", 0))
    return max(0, upgrades_earned(int(sheet.get("level", 1))) - used)


# ---- mastery (levels 51-100) -----------------------------------------------------------


def _fighting(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in sheet.get("powers") or [] if p.get("effect") != "utility"]


def mastery_for(sheet: dict[str, Any], rank: int, taken: set[str] | None = None) -> dict[str, Any] | None:
    """The ability rank ``rank`` (11-20) masters: the one learned ten ranks before, else the
    strongest not yet mastered (ties to the earliest)."""
    taken = taken or set()
    pool = [p for p in _fighting(sheet) if p["id"] not in taken and int(p.get("tier", 0)) > 0]
    if not pool:
        pool = [p for p in _fighting(sheet) if p["id"] not in taken]
    if not pool:
        return None
    same = [p for p in pool if int(p.get("level", 1)) == rank - lv.CLASS_RANKS]
    if same:
        return same[0]
    return max(pool, key=lambda p: (int(p.get("tier", 0)), -int(p.get("level", 1))))


def mastered(sheet: dict[str, Any]) -> set[str]:
    """Ids of the hero's mastered abilities at their level."""
    level = int(sheet.get("level", 1))
    out: set[str] = set()
    if level >= SUBCLASS_TIER_TWO and sheet.get("subclass"):
        out |= {p["id"] for p in _fighting(sheet) if str(p["id"]).startswith("sub-")}
    for r in range(lv.CLASS_RANKS + 1, lv.rank(level) + 1):
        p = mastery_for(sheet, r, out)
        if p:
            out.add(p["id"])
    return out


def master(card: dict[str, Any]) -> dict[str, Any]:
    """A mastered ability's card: every number 20% higher (at least +1), marked."""
    if card.get("mastered"):
        return card
    for e in (card.get("effects") or []) + (card.get("fallback") or []):
        if isinstance(e.get("amount"), (int, float)):
            e["amount"] = max(int(e["amount"]) + 1, round(e["amount"] * MASTERY))
    card["mastered"] = True
    card["name"] = f"{card['name']} (mastered)"
    return card


# ---- the capstone (level 96) -----------------------------------------------------------


def capstone(sheet: dict[str, Any]) -> dict[str, Any] | None:
    """The hero's capstone card from level 96: their gimmick's strongest card (the
    neutral library's without one), made at legendary strength."""
    if int(sheet.get("level", 1)) < CAPSTONE_LEVEL:
        return None
    from app.play.cards import gimmicks as gm
    from app.play.cards import recipes as rcp

    g = gm.get(gm.of_sheet(sheet))
    pool = list(g.recipes) if g else list(rcp.NEUTRAL)
    want = "heal" if sheet.get("class_role") == "support" else "damage"
    plain = [r for r in pool if any(e.get("do") in (want, "damage") for e in r.get("effects") or [])]
    pool = plain or pool
    order = {"common": 0, "uncommon": 1, "rare": 2, "epic": 3, "legendary": 4}
    lanes = set(gm.lanes_of(sheet, g.id)) if g else set()

    def rank_(r: dict[str, Any]) -> tuple:
        does = {e.get("do") for e in r.get("effects") or []}
        return (order.get(r.get("rarity", "common"), 0), r.get("lane") in lanes, want in does,
                int(r.get("cost", 1)), r["key"])  # fmt: skip

    best = max(pool, key=rank_)
    c = rcp.build(best, int(sheet.get("level", 1)), CAPSTONE_RARITY)
    c["rarity"] = CAPSTONE_RARITY
    c["name"] = "Capstone: " + (gm.card_name(sheet, best["key"], c["name"]) if g else c["name"])
    c["key"] = f"capstone:{best['key']}"
    c["source"] = "capstone"
    c["capstone"] = True
    return c
