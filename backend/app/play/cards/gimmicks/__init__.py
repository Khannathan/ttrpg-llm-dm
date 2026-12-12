"""Class gimmicks: the signature mechanic each class's deck is built around.

A gimmick is a small coded module (``Gimmick``): its state in a fight, the effects only its
cards use (priced on the value curve and worded like any other block), its hooks into the
round (start of turn, a card played, end of turn, the end of the heroes' phase, a foe
falling), the widget the battle screen draws for it, its starter cards and recipes, and
what carries over to the hero sheet after a fight (a Thrall's Bond, a Regalia's forge).

A fighter's gimmick rides on it as ``h["gimmick"] = {"id": ..., "state": {...}}``; the
hero sheet keeps its choice in ``sheet["gimmick"]`` and its growth in
``sheet["gimmick_growth"][id]``.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, Callable

GROWTH_PER_RANK = 0.08  # Bond and forge levels: +8% a rank
LEVELS_PER_RANK = 5  # growth is capped at one rank per 5 hero levels
MAX_RANK = 10


class Effect:
    """One effect only a gimmick's cards use: its price (damage points at this level), its
    words, and what it does in a fight."""

    def __init__(self, price: Callable[[dict[str, Any], int], float], text: Callable[[dict[str, Any]], str],
                 apply: Callable[..., None], on_foe: bool = False, damage: bool = False) -> None:  # fmt: skip
        """``apply(battle, rng, h, e, aimed, card)``; ``on_foe``: aimed at foes (an area card
        prices it higher); ``damage``: counts as the card's damage (Pierce, Drain, Follow-up)."""
        self.price, self.text, self.apply, self.on_foe, self.damage = price, text, apply, on_foe, damage


class Gimmick:
    """The base: every hook does nothing. A gimmick module subclasses it and registers one."""

    id = ""
    name = ""
    resource = ""  # the default word for its resource; a world's AI renames it
    blurb = ""
    widget = "counter"
    roles: tuple[str, ...] = ()
    lanes: dict[str, str] = {}
    twists: dict[str, str] = {}
    starters: tuple[str, ...] = ()  # recipe keys: the two cards every hero of it starts with
    effects: dict[str, Effect] = {}
    scales: dict[str, tuple[str, float]] = {}  # extra ``scale`` sources: words, expected count
    recipes: list[dict[str, Any]] = []
    grows = False  # keeps something on the hero sheet between fights

    # ---- in a fight ----
    def setup(self, battle: dict[str, Any], h: dict[str, Any], growth: dict[str, Any], rng: random.Random) -> None:
        pass

    def start_turn(self, battle: dict[str, Any], h: dict[str, Any], rng: random.Random) -> None:
        pass

    def card_played(self, battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any], rng: random.Random) -> None:
        pass

    def end_turn(self, battle: dict[str, Any], h: dict[str, Any], rng: random.Random) -> None:
        pass

    def phase_end(self, battle: dict[str, Any], h: dict[str, Any], rng: random.Random) -> None:
        """The heroes' phase is over, before the foes act."""

    def foe_down(self, battle: dict[str, Any], h: dict[str, Any], foe: dict[str, Any]) -> None:
        pass

    def minion_down(self, battle: dict[str, Any], h: dict[str, Any], minion: dict[str, Any]) -> None:
        """One of the hero's own minions (a thrall) fell."""

    def boost(self, battle: dict[str, Any], h: dict[str, Any], kind: str, amount: int, card: dict[str, Any] | None,
              target: dict[str, Any] | None = None) -> int:  # fmt: skip
        """The hero's own ``damage`` (an attack) or ``guard`` (a Guard effect) after the
        gimmick's say (a stance, Heat, a Foretold card). ``card``: the card being played;
        ``target``: whom an attack hits."""
        return amount

    def incoming(self, battle: dict[str, Any], h: dict[str, Any], src: dict[str, Any], amount: int) -> int:
        """A foe's blow on the hero, before Guard (Hidden halves it)."""
        return amount

    def dealt(self, battle: dict[str, Any], h: dict[str, Any], target: dict[str, Any], lost: int) -> None:
        """The hero's attack took ``lost`` HP from a foe (Siphon)."""

    def keep_guard(self, battle: dict[str, Any], h: dict[str, Any]) -> int:
        """Guard the hero keeps as their turn starts (Bulwark); 0 for everyone else."""
        return 0

    def hidden(self, h: dict[str, Any]) -> bool:
        """Foes pick someone else while there is anyone else (Shadow)."""
        return False

    def hit_taken(self, battle: dict[str, Any], h: dict[str, Any], src: dict[str, Any], lost: int, broke: bool) -> None:
        """The hero was hit: ``lost`` HP, ``broke`` if it took the last of their Guard."""

    def extra_plays(self, battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]) -> int:
        """How many more times this card's effects happen (Radiance)."""
        return 0

    def count(self, battle: dict[str, Any], h: dict[str, Any], of: str) -> int:
        """How many of one of this gimmick's ``scales`` the hero has now."""
        return 0

    def can_pay(self, h: dict[str, Any], card: dict[str, Any]) -> tuple[bool, str]:
        return True, ""

    def pay(self, battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]) -> None:
        pass

    def card_value(self, card: dict[str, Any], level: int) -> float:
        """Value a card's gimmick fields add (or cost: a Tribute price is negative)."""
        return 0.0

    def card_text(self, card: dict[str, Any]) -> list[str]:
        return []

    def view(self, battle: dict[str, Any], h: dict[str, Any]) -> dict[str, Any]:
        return {}

    def estimate(self, battle: dict[str, Any], h: dict[str, Any], e: dict[str, Any]) -> int:
        """The damage one of this gimmick's damage effects would deal now (the card policy)."""
        return int(e.get("amount", 0))

    def score(self, battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]) -> float:
        """Extra worth the game's card policy sees in a card for this gimmick (companions)."""
        return 0.0

    # ---- between fights ----
    def after_fight(self, sheet: dict[str, Any], h: dict[str, Any], battle: dict[str, Any]) -> list[str]:
        return []

    def describe_growth(self, sheet: dict[str, Any]) -> dict[str, Any] | None:
        return None


REGISTRY: dict[str, Gimmick] = {}
EFFECTS: dict[str, Effect] = {}
DAMAGE_LIKE: set[str] = set()
SCALES: dict[str, tuple[str, float]] = {}


def register(g: Gimmick) -> Gimmick:
    REGISTRY[g.id] = g
    for k, e in g.effects.items():
        EFFECTS[k] = e
        if e.damage:
            DAMAGE_LIKE.add(k)
    SCALES.update(g.scales)
    return g


def get(gid: str | None) -> Gimmick | None:
    return REGISTRY.get(gid or "")


def of_fighter(h: dict[str, Any]) -> Gimmick | None:
    return get((h.get("gimmick") or {}).get("id"))


def state(h: dict[str, Any]) -> dict[str, Any]:
    return (h.get("gimmick") or {}).setdefault("state", {})


def twist(h: dict[str, Any]) -> str:
    """The fighter's subclass twist on its gimmick ('' without a subclass)."""
    return str((h.get("gimmick") or {}).get("twist") or "")


def twist_of(sheet: dict[str, Any], gid: str) -> str:
    """A hero's twist: what their subclass does to their gimmick. The subclass's own pick
    when it made one for this gimmick, else one picked by the subclass's name."""
    g = get(gid)
    sub = sheet.get("subclass") or {}
    if not g or not g.twists or not sub.get("name"):
        return ""
    chosen = (sub.get("twists") or {}).get(gid)
    if chosen in g.twists:
        return chosen
    keys = sorted(g.twists)
    return keys[_hash(str(sub["name"])) % len(keys)]


def hook(name: str, battle: dict[str, Any], *args: Any) -> None:
    """Run a hook for every party fighter with a gimmick (args after the hero)."""
    from app.play.cards import engine as eng

    for h in [f for f in battle["fighters"] if f["side"] == "party" and eng.alive(f)]:
        g = of_fighter(h)
        if g and battle["status"] == "active":
            getattr(g, name)(battle, h, *args)


# ---- growth that carries over ------------------------------------------------------------


def rank_cap(level: int) -> int:
    """The highest Bond or forge level a hero of this level may hold: one per 5 levels."""
    return max(0, min(MAX_RANK, int(level) // LEVELS_PER_RANK))


def rank_of(points: int, per: int, cap: int) -> int:
    """Rank n needs ``per * n`` more points than rank n-1."""
    rank, need = 0, per
    while rank < cap and points >= need:
        rank += 1
        need += per * (rank + 1)
    return rank


def points_for(rank: int, per: int) -> int:
    """Points to reach this rank."""
    return sum(per * n for n in range(1, rank + 1))


def growth(sheet: dict[str, Any], gid: str) -> dict[str, Any]:
    return sheet.setdefault("gimmick_growth", {}).setdefault(gid, {})


# ---- which gimmick a hero has ----------------------------------------------------------------


def for_class(name: str) -> str:
    """Until classes pick their own (stage 5): a gimmick picked by the class's name."""
    ids = sorted(REGISTRY)
    if not ids:
        return ""
    return ids[int(hashlib.sha1(name.strip().lower().encode()).hexdigest(), 16) % len(ids)]


def of_sheet(sheet: dict[str, Any]) -> str:
    """The hero's gimmick: their own choice, else their class's."""
    gid = sheet.get("gimmick")
    if gid == "none":
        return ""
    if gid in REGISTRY:
        return gid
    klass = sheet.get("class") or {}
    if klass.get("gimmick") in REGISTRY:
        return klass["gimmick"]
    return for_class(str(klass.get("name") or ""))


def _hash(text: str) -> int:
    return int(hashlib.sha1(text.strip().lower().encode()).hexdigest()[:12], 16)


WORD_MAX = 18  # letters in a world's own name for a gimmick's resource


def clean_word(word: Any, default: str) -> str:
    """A class's name for its resource: one or two plain words, else the gimmick's own."""
    words = str(word or "").replace("_", " ").split()
    w = " ".join(words).strip(" .,:;!-")
    if not w or len(words) > 2 or len(w) > WORD_MAX or not all(ch.isalpha() or ch in " '-" for ch in w):
        return default
    return w[:1].upper() + w[1:]


def assign(classes: list[dict[str, Any]], taken: set[str] | None = None) -> list[dict[str, Any]]:
    """Give every class a gimmick of its own: the world builder's pick when it named a real
    one no other class has, else one that fits the class's role, picked by its name. Each
    also gets two of the gimmick's lanes (the card families its class cards lean to) and its
    word for the resource. ``taken``: gimmicks other classes of the world already have."""
    used = set(taken or ())
    out = []
    for c in classes:
        c = dict(c)
        gid = str(c.get("gimmick") or "").strip().lower().replace(" ", "_")
        if gid not in REGISTRY or gid in used:
            gid = _fitting(str(c.get("name") or ""), str(getattr(c.get("role"), "value", c.get("role")) or ""), used)
        used.add(gid)
        g = REGISTRY[gid]
        c["gimmick"] = gid
        c["gimmick_word"] = clean_word(c.get("gimmick_word"), g.resource)
        lanes = [x for x in (c.get("gimmick_lanes") or []) if x in g.lanes]
        if len(lanes) < 2:
            order = sorted(g.lanes, key=lambda x: _hash(f"{c.get('name')}:{x}"))
            lanes = list(dict.fromkeys([*lanes, *order]))[: min(2, len(g.lanes))]
        c["gimmick_lanes"] = lanes[:2]
        out.append(c)
    return out


def _fitting(name: str, role: str, used: set[str]) -> str:
    ids = sorted(REGISTRY)
    for pool in ([i for i in ids if i not in used and role in REGISTRY[i].roles], [i for i in ids if i not in used], ids):
        if pool:
            return pool[_hash(name) % len(pool)]
    return ids[0]


def menu() -> str:
    """The gimmick list the world builder picks from: one short line each."""
    return "\n".join(f"- {g.id} ({'/'.join(g.roles)}): {g.blurb.split('.')[0]}." for g in REGISTRY.values())


def word_of(sheet: dict[str, Any], gid: str) -> str:
    """What this hero's class calls the gimmick's resource (its own gimmick only)."""
    g = get(gid)
    klass = sheet.get("class") or {}
    if not g:
        return ""
    return clean_word(klass.get("gimmick_word"), g.resource) if klass.get("gimmick") == gid else g.resource


def card_name(sheet: dict[str, Any], key: str, default: str) -> str:
    """A gimmick card's name as the hero's class calls it (characters/card_names.py)."""
    return str(((sheet.get("class") or {}).get("card_names") or {}).get(key) or default)


def lanes_of(sheet: dict[str, Any], gid: str) -> list[str]:
    """The lanes the hero's class leans to (none when the hero took another class's gimmick)."""
    klass = sheet.get("class") or {}
    g = get(gid)
    if not g or klass.get("gimmick") != gid:
        return []
    return [x for x in klass.get("gimmick_lanes") or [] if x in g.lanes]


def _starter_cards(g: Gimmick) -> list[dict[str, str]]:
    from app.play.cards import recipes as rcp

    out = []
    for k in g.starters:
        try:
            c = rcp.build(k, 1)
        except Exception:  # noqa: BLE001 - a preview never breaks over one card
            continue
        out.append({"name": c["name"], "cost": str(c["cost"]), "text": rcp.cat.card_text(c)})
    return out


def previews() -> list[dict[str, Any]]:
    """Every gimmick for the hero creator: what it does and the two cards it starts with."""
    return [{"id": g.id, "name": g.name, "blurb": g.blurb, "resource": g.resource, "roles": list(g.roles),
             "lanes": g.lanes, "starters": _starter_cards(g)} for g in REGISTRY.values()]  # fmt: skip


def how_it_plays(gid: str, klass: dict[str, Any] | None = None) -> str:
    """The class's "How it plays" page in the codex: its gimmick in plain words."""
    g = get(gid)
    if not g:
        return ""
    klass = klass or {}
    word = clean_word(klass.get("gimmick_word"), g.resource)
    lanes = [x for x in klass.get("gimmick_lanes") or [] if x in g.lanes] or list(g.lanes)
    starters = [f"{c['name']} ({c['text']})" for c in _starter_cards(g)]
    lines = [f"Deck gimmick: {g.name}" + (f" (its resource is called {word})" if word != g.resource else "") + ".",
             g.blurb,
             "Its cards lean to: " + "; ".join(f"{x.title()}: {g.lanes[x]}" for x in lanes) + ".",
             "Every hero of it starts with " + ", ".join(starters) + "." if starters else "",
             "Its abilities carry a small " + g.name + " rider, too."]  # fmt: skip
    if g.twists:
        lines.append("Subclasses twist it, one of three ways: " + "; ".join(g.twists.values()) + ".")
    return "\n".join(x for x in lines if x)


def class_picks(gid: str, seed: str, lanes: list[str] | None = None) -> list[str]:
    """The two class cards a new hero starts with (until class pools arrive): two common
    recipes of their gimmick from two different lanes (an earner and a spender, say), picked
    by the hero's id."""
    g = get(gid)
    if not g:
        return []
    pool = [r for r in g.recipes if r["rarity"] == "common" and r["key"] not in g.starters]
    rng = random.Random(int(hashlib.sha1(seed.encode()).hexdigest()[:12], 16))
    rng.shuffle(pool)
    if lanes:  # one card from each of the class's own lanes
        picks = [next((r["key"] for r in pool if r.get("lane") == lane), None) for lane in lanes[:2]]
        picks = [k for k in dict.fromkeys(picks) if k]
        picks += [r["key"] for r in pool if r["key"] not in picks][: 2 - len(picks)]
        return picks
    starter_lanes = {r.get("lane") for r in g.recipes if r["key"] in g.starters}
    out: list[str] = []
    lanes: set[str] = set()
    for want_new in (True, False):
        for r in pool:
            if len(out) == 2:
                return out
            lane = r.get("lane") or ""
            if r["key"] in out or (want_new and (lane in lanes or (lane and lane in starter_lanes and len(g.lanes) > 2))):
                continue
            out.append(r["key"])
            lanes.add(lane)
    return out


def inner_value(effects: list[dict[str, Any]], level: int, target: str = "foe") -> float:
    """What a list of effects held for later (a ritual, a glyph) is worth played now."""
    from app.play.cards import catalog as cat

    pseudo = {"uid": "", "type": "gambit", "target": target, "effects": effects, "keywords": ["reach"], "cost": 1}
    return cat.value(pseudo, level)


def inner_text(effects: list[dict[str, Any]]) -> str:
    from app.play.cards import catalog as cat

    words = " ".join(cat._effect_text(e, "foe" if e["do"] in ("damage", "status") else "self") for e in effects).strip()
    harmful = any(e["do"] in ("damage", "status") for e in effects)
    return words.rstrip(".") + (" (to a random foe)" if harmful else "")


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text


def recipe(key: str) -> dict[str, Any] | None:
    for g in REGISTRY.values():
        for r in g.recipes:
            if r["key"] == key:
                return r
    return None


def all_recipes() -> list[dict[str, Any]]:
    return [r for g in REGISTRY.values() for r in g.recipes]


from app.play.cards.gimmicks import (  # noqa: E402,F401
    blades,
    blood,
    bulwark,
    coin,
    command,
    constructs,
    devotion,
    dice,
    echoes,
    elements,
    flow,
    fury,
    glyphs,
    heat,
    momentum,
    omens,
    pact,
    quarry,
    reckoning,
    rituals,
    rot,
    shadow,
    siphon,
    stances,
    thrall,
    tribute,
    verses,
    wild,
)
