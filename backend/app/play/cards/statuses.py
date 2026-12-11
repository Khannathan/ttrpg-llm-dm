"""Statuses in card fights, built from a kit of parts.

A status is a definition: what it does (its *parts*), how its stacks add up (*stacking*),
how it wears off (*fades*), which *tags* a cleanse can name, and, for a few, whether it
*lingers* on the hero after the fight. The game's own nine statuses (``BASE``) are built
from the same parts. With the world setting "Invented statuses" on, the world model invents
more at world creation (app/worldgen/statuses.py); ``check`` keeps each one inside the
kit's bounds and ``price`` values it per stack, so a card or foe that applies it can be
sized like any other.

Each invented status stands in for one of the game's own (``like``): wherever the game
would poison, a world with "Rotblight" (like poisoned) applies Rotblight instead, with its
stacks rescaled by price so the hit is worth the same (``stand_in``).

Stacks are kept as ``{"poisoned": 3, ...}`` on each fighter; a fight's invented definitions
ride along in ``battle["status_defs"]`` and every function here takes them as ``defs``
(None: the game's own only). Keys starting with "_" are bookkeeping, never shown.

The one hard rule: nothing stops a fighter from acting two turns in a row. A fighter that
lost its turn (or an Action) to a status is *steady* until the end of its next turn, and
no status that takes a turn can be put on it meanwhile.
"""

from __future__ import annotations

import re
import zlib
from typing import Any

Defs = dict[str, dict[str, Any]] | None

# ---- the kit ---------------------------------------------------------------------------

# Every part: who it's good for, which number it takes and its bounds, and its rules text.
PARTS: dict[str, dict[str, Any]] = {
    # in fights
    "hurt": {"side": "debuff", "arg": "when", "text": "Loses HP equal to its stacks at the {when} of its turn."},
    "mend": {"side": "buff", "arg": None, "text": "Recovers HP equal to its stacks at the start of its turn."},
    "shield": {"side": "buff", "arg": None, "text": "Gains Guard equal to its stacks at the start of its turn."},
    "weaker": {"side": "debuff", "arg": "pct", "text": "Its attacks deal {pct}% less."},
    "stronger": {"side": "buff", "arg": None, "text": "Each attack deals damage equal to its stacks more."},
    "fiercer": {"side": "buff", "arg": "pct", "text": "Its attacks deal {pct}% more."},
    "exposed": {"side": "debuff", "arg": "pct", "text": "Takes {pct}% more attack damage."},
    "sturdy": {"side": "buff", "arg": "pct", "text": "Takes {pct}% less attack damage."},
    "fewer_cards": {"side": "debuff", "arg": "n", "text": "A hero draws {n} card{s} fewer."},
    "more_cards": {"side": "buff", "arg": "n", "text": "A hero draws {n} card{s} more."},
    "lose_turn": {"side": "debuff", "arg": None, "text": "A hero gets 1 Action fewer next turn; a foe loses its next move."},
    "short_reach": {"side": "debuff", "arg": None, "text": "Its attacks can't reach the back row."},
    "taunt": {"side": "buff", "arg": None, "text": "Foes attack it."},
    # outside fights (only while it lingers)
    "checks": {"side": "either", "arg": "n", "text": "{sign}{n} to checks until a {until} rest.", "outside": True},
}
BOUNDS = {"pct": (10, 50), "n": (1, 2), "checks": (-5, 5)}
WHENS = ("start", "end")
STACKING = ("add", "once", "max")  # add stacks / always 1 / keep the higher
FADE_HOW = ("one", "half", "all", "never")  # lose a stack / half / all / last the fight
LINGER = ("short", "long")  # rest that ends it after the fight
LIKES = ("poisoned", "burning", "frightened", "blinded", "prone", "restrained", "stunned", "might")
MAX_PARTS = 3
MAX_WORLD = 120  # invented statuses a world may hold (every continent adds its own)
STEADY = "_steady"
MAX_STACKS = 30  # a hard cap, whatever a card or foe asks for


def _d(word: str, kind: str, tags: list[str], stacking: str, when: str, how: str,
       parts: list[dict[str, Any]], price: float, like: str | None = None) -> dict[str, Any]:
    return {"word": word, "kind": kind, "tags": tags + [kind], "stacking": stacking,
            "fades": {"when": when, "how": how}, "parts": parts, "price": price, "like": like}  # fmt: skip


# The game's own statuses, from the kit. Prices are the tuned ones the card budget uses.
BASE: dict[str, dict[str, Any]] = {
    "poisoned": _d("poisoned", "debuff", ["poison"], "add", "start", "one", [{"part": "hurt", "when": "start"}], 1.5),
    "burning": _d("burning", "debuff", ["fire"], "add", "end", "half", [{"part": "hurt", "when": "end"}], 1.5),
    "frightened": _d("frightened", "debuff", ["fear", "mind"], "add", "end", "one", [{"part": "weaker", "pct": 25}], 3.0),
    "blinded": _d("blinded", "debuff", ["sight"], "add", "end", "one",
                  [{"part": "weaker", "pct": 25}, {"part": "short_reach"}], 3.5),  # fmt: skip
    "prone": _d("knocked prone", "debuff", ["footing"], "once", "start", "all", [{"part": "exposed", "pct": 50}], 4.0),
    "restrained": _d("restrained", "debuff", ["bind"], "add", "end", "one",
                     [{"part": "exposed", "pct": 50}, {"part": "fewer_cards", "n": 1}], 3.0),  # fmt: skip
    "stunned": _d("stunned", "debuff", ["daze", "mind"], "once", "start", "all", [{"part": "lose_turn"}], 8.0),
    "might": _d("mighty", "buff", ["strength"], "add", "end", "never", [{"part": "stronger"}], 4.0),
    "taunting": _d("taunting", "buff", ["taunt"], "once", "start", "all", [{"part": "taunt"}], 1.0),
    # The Reckoning gimmick's mark (cards/gimmicks/reckoning.py): no parts, the engine claims the foe.
    "reckoning": _d("reckoning", "debuff", ["doom"], "add", "end", "never", [], 1.0),
}
BASE["reckoning"].update(cap=9999, engine=True, note="As the heroes' turn ends, a foe whose Reckoning has reached its HP falls.")
for _k, _v in BASE.items():
    _v.update(id=_k, name=_k.capitalize())
TYPICAL_STACKS = {"poisoned": 3, "burning": 3, "frightened": 2, "blinded": 2, "restrained": 1,
                  "prone": 1, "stunned": 1, "might": 2}  # fmt: skip
STATUSES: dict[str, str] = {}  # filled below: the game's own statuses' rules text


def lookup(name: str, defs: Defs = None) -> dict[str, Any] | None:
    if defs and name in defs:
        return defs[name]
    return BASE.get(name)


def _parts(name: str, defs: Defs) -> list[dict[str, Any]]:
    d = lookup(name, defs)
    return d["parts"] if d else []


def _active(statuses: dict[str, int], defs: Defs):
    """(name, stacks, part) for every part of every status the fighter has."""
    for name, stacks in statuses.items():
        if name.startswith("_") or stacks <= 0:
            continue
        for p in _parts(name, defs):
            yield name, stacks, p


# ---- rules text and price --------------------------------------------------------------


def part_text(p: dict[str, Any], linger: str | None = None) -> str:
    spec = PARTS[p["part"]]
    n = int(p.get("n", 1))
    return spec["text"].format(
        when=p.get("when", "start"), pct=p.get("pct", 0), n=abs(n), s="" if abs(n) == 1 else "s",
        sign="+" if n >= 0 else "-", until=linger or "long",
    )


def rules_text(d: dict[str, Any]) -> str:
    """What it does, in the game's words (never the model's)."""
    bits = [part_text(p, d.get("linger")) for p in d["parts"]]
    if d.get("note"):
        bits.append(d["note"])
    how = d["fades"]["how"]
    when = d["fades"]["when"]
    if how == "one":
        bits.append(f"Loses a stack at the {when} of its turn.")
    elif how == "half":
        bits.append(f"Halves at the {when} of its turn.")
    elif how == "all" and not any(p["part"] == "lose_turn" for p in d["parts"]):
        bits.append(f"Ends at the {when} of its next turn.")
    elif how == "never":
        bits.append("Lasts the fight.")
    if d["stacking"] == "once":
        bits.append("Doesn't stack.")
    elif d["stacking"] == "max":
        bits.append("A stronger dose replaces a weaker one.")
    if d.get("linger") and not any(p["part"] == "checks" for p in d["parts"]):
        bits.append(f"Stays after the fight until a {d['linger']} rest.")
    return " ".join(bits)


for _k, _v in BASE.items():
    STATUSES[_k] = rules_text(_v)

# How many rounds a stack's effect lasts, on average, by how it fades.
_ROUNDS = {"one": 1.0, "half": 1.3, "all": 1.0, "never": 3.0}
# What one point of each part is worth for one round, on the card budget's scale.
_PART_PRICE = {
    "hurt": 1.0, "mend": 1.2, "shield": 0.9, "stronger": 1.3, "weaker": 0.12, "fiercer": 0.12,
    "exposed": 0.07, "sturdy": 0.07, "fewer_cards": 1.0, "more_cards": 1.0, "lose_turn": 8.0,
    "short_reach": 0.5, "taunt": 1.0, "checks": 0.15,
}  # fmt: skip


def price(d: dict[str, Any]) -> float:
    """What one stack is worth on the card budget (the game's own carry their tuned price)."""
    if d.get("price") is not None and d.get("id") in BASE and d is BASE.get(d["id"]):
        return float(d["price"])
    rounds = _ROUNDS[d["fades"]["how"]]
    total = 0.0
    for p in d["parts"]:
        part = p["part"]
        each = _PART_PRICE[part]
        if part in ("weaker", "fiercer", "exposed", "sturdy"):
            total += each * int(p["pct"]) * rounds
        elif part in ("fewer_cards", "more_cards"):
            total += each * int(p.get("n", 1)) * rounds
        elif part == "checks":
            total += each * abs(int(p.get("n", 1)))
        elif part == "lose_turn":
            total += each
        elif part in ("hurt", "mend", "shield", "stronger"):
            total += each * (rounds if d["fades"]["how"] != "one" else 1.5)
        else:
            total += each * rounds
    return round(max(0.5, total), 2)


# ---- checking what the model invented -----------------------------------------------------


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s[:30] or "status"


def check(raw: dict[str, Any], taken: set[str] | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """Fit an invented status to the kit: unknown parts go, numbers are clamped, the turn
    rule is kept. Returns (definition, notes); None if nothing usable was left."""
    notes: list[str] = []
    name = " ".join(str(raw.get("name", "")).split())[:40]
    if not name:
        return None, ["no name"]
    sid = slug(name)
    if sid in BASE or (taken and sid in taken):
        return None, [f"{name}: the name is taken"]
    like = raw.get("like")
    if like not in LIKES:
        return None, [f"{name}: stands in for nothing the game knows ({like})"]
    kind = "buff" if like == "might" else "debuff"
    parts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in raw.get("parts") or []:
        part = p.get("part") if isinstance(p, dict) else None
        spec = PARTS.get(part or "")
        if not spec:
            notes.append(f"{name}: dropped an unknown part ({part})")
            continue
        if part in seen:
            continue
        if spec["side"] not in (kind, "either"):
            notes.append(f"{name}: dropped {part} (a {spec['side']} part on a {kind})")
            continue
        if part == "lose_turn" and like != "stunned":
            notes.append(f"{name}: only a stand-in for Stunned may take a turn")
            continue
        q: dict[str, Any] = {"part": part}
        if spec["arg"] == "when":
            q["when"] = p.get("when") if p.get("when") in WHENS else "start"
        elif spec["arg"] == "pct":
            q["pct"] = _clamp(p.get("pct"), *BOUNDS["pct"], default=25)
        elif part == "checks":
            n = _clamp(p.get("n"), *BOUNDS["checks"], default=-2)
            if n == 0:
                continue
            if (n > 0) != (kind == "buff"):
                n = -n
            q["n"] = n
        elif spec["arg"] == "n":
            q["n"] = _clamp(p.get("n"), *BOUNDS["n"], default=1)
        parts.append(q)
        seen.add(part)
        if len(parts) == MAX_PARTS:
            break
    if not any(not PARTS[p["part"]].get("outside") for p in parts):
        return None, notes + [f"{name}: does nothing in a fight"]
    fades = raw.get("fades") or {}
    how = fades.get("how") if fades.get("how") in FADE_HOW else "one"
    when = fades.get("when") if fades.get("when") in WHENS else "end"
    stacking = raw.get("stacking") if raw.get("stacking") in STACKING else "add"
    if "lose_turn" in seen:
        stacking, how, when = "once", "all", "start"
    if how == "never" and kind == "debuff" and "hurt" in seen:
        how = "one"
        notes.append(f"{name}: harm that never fades now loses a stack a turn")
    linger = raw.get("linger") if raw.get("linger") in LINGER else None
    if "checks" in seen and not linger:
        linger = "long"
    if linger and "checks" not in seen:
        linger = None
    tags = [slug(t)[:16] for t in (raw.get("tags") or []) if str(t).strip()][:3]
    tags = list(dict.fromkeys(tags + [kind]))
    d = {
        "id": sid, "name": name, "word": (str(raw.get("word") or "").strip() or name).lower()[:30],
        "kind": kind, "tags": tags, "stacking": stacking, "fades": {"when": when, "how": how},
        "parts": parts, "like": like, "linger": linger,
        "flavor": " ".join(str(raw.get("flavor", "")).split())[:200],
    }  # fmt: skip
    d["price"] = price(d)
    cap = 1.75 * BASE[like]["price"] * TYPICAL_STACKS[like]
    if d["price"] > cap:
        return None, notes + [f"{name}: too strong ({d['price']} a stack; at most {round(cap, 1)})"]
    d["text"] = rules_text(d)
    return d, notes


def _clamp(v: Any, lo: int, hi: int, default: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def check_all(raws: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    out: list[dict[str, Any]] = []
    notes: list[str] = []
    for raw in raws[:MAX_WORLD]:
        d, why = check(raw, {x["id"] for x in out})
        notes += why
        if d:
            out.append(d)
    return out, notes


def as_defs(world: list[dict[str, Any]] | None) -> Defs:
    return {d["id"]: d for d in world} if world else None


# ---- standing in -----------------------------------------------------------------------------


def stand_in(name: str, stacks: int, defs: Defs, key: str) -> tuple[str, int]:
    """The world's own version of a game status, if it has one (picked by ``key``, so the
    same foe or card always uses the same one), with stacks worth about as much."""
    if not defs:
        return name, stacks
    options = sorted(k for k, d in defs.items() if d.get("like") == name)
    if not options:
        return name, stacks
    pick = defs[options[zlib.crc32(key.encode()) % len(options)]]
    if pick["stacking"] == "once":
        return pick["id"], 1
    worth = BASE[name]["price"] * max(1, int(stacks)) if name in BASE else pick["price"]
    return pick["id"], max(1, round(worth / pick["price"]))


def localize_card(card: dict[str, Any], defs: Defs) -> dict[str, Any]:
    """A card with the world's statuses in place of the game's own (a copy if changed):
    in its effects, their conditions and scaling, its triggers and next-turn effects."""
    if not defs:
        return card
    import copy as _copy

    out = _copy.deepcopy(card)
    key = card.get("name", "")

    def name_of(s: str) -> str:
        return stand_in(s, 1, defs, key)[0] if s in BASE else s

    def fix(effects: list[dict[str, Any]]) -> None:
        for e in effects or []:
            if e.get("do") == "status":
                e["status"], e["stacks"] = stand_in(e["status"], int(e.get("stacks", 1)), defs, key)
                d = lookup(e["status"], defs)
                if d and e["status"] not in BASE:
                    e["label"] = d["name"]
            elif e.get("status"):  # detonate, multiply, spread
                e["status"] = name_of(e["status"])
            if e.get("if_status"):
                e["if_status"] = name_of(e["if_status"])
            if (e.get("scale") or {}).get("status"):
                e["scale"]["status"] = name_of(e["scale"]["status"])
            if e.get("do") == "next_turn":
                fix(e.get("effects") or [])

    fix(out.get("effects", []))
    fix(out.get("fallback") or [])
    for effects in (out.get("on") or {}).values():
        fix(effects)
    return out


def localize_move(move: dict[str, Any], defs: Defs, key: str) -> None:
    """A foe's move, the same way (in place)."""
    if defs and move.get("status"):
        move["status"], move["stacks"] = stand_in(move["status"], int(move.get("stacks", 1)), defs, key)
    if defs and move.get("might"):
        sid, n = stand_in("might", int(move["might"]), defs, key)
        if sid != "might":
            move.pop("might")
            move["status_self"], move["stacks_self"] = sid, n


# ---- in a fight ----------------------------------------------------------------------------


def add(statuses: dict[str, int], name: str, stacks: int = 1, defs: Defs = None) -> bool:
    """Put stacks on a fighter. False if it can't take them (unknown, or steady)."""
    d = lookup(name, defs)
    if not d or stacks <= 0:
        return False
    if any(p["part"] == "lose_turn" for p in d["parts"]) and statuses.get(STEADY):
        return False
    cap = int(d.get("cap") or MAX_STACKS)
    if d["stacking"] == "once":
        statuses[name] = 1
    elif d["stacking"] == "max":
        statuses[name] = min(cap, max(statuses.get(name, 0), stacks))
    else:
        statuses[name] = min(cap, statuses.get(name, 0) + stacks)
    return True


def has(statuses: dict[str, int], name: str) -> bool:
    return statuses.get(name, 0) > 0


def has_part(statuses: dict[str, int], part: str, defs: Defs = None) -> bool:
    return any(p["part"] == part for _, _, p in _active(statuses, defs))


def part_total(statuses: dict[str, int], part: str, defs: Defs = None, key: str = "n") -> int:
    return sum(int(p.get(key, 1)) for _, _, p in _active(statuses, defs) if p["part"] == part)


def cleanse(statuses: dict[str, int], tag: str, defs: Defs = None) -> list[str]:
    """Remove every status carrying this tag ("debuff" for all of them). Returns their names."""
    gone = [k for k in statuses if not k.startswith("_") and tag in ((lookup(k, defs) or {}).get("tags") or [])]
    for k in gone:
        del statuses[k]
    return gone


def attack_damage(amount: int, attacker: dict[str, int], target: dict[str, int], defs: Defs = None) -> int:
    """An attack's damage after the attacker's and target's statuses (before Guard)."""
    flat = sum(stacks for _, stacks, p in _active(attacker, defs) if p["part"] == "stronger")
    amount += flat
    pct = 100
    pct -= max([p["pct"] for _, _, p in _active(attacker, defs) if p["part"] == "weaker"], default=0)
    pct += max([p["pct"] for _, _, p in _active(attacker, defs) if p["part"] == "fiercer"], default=0)
    if pct != 100:
        amount = int(amount * pct / 100)
    took = 100
    took += max([p["pct"] for _, _, p in _active(target, defs) if p["part"] == "exposed"], default=0)
    took -= max([p["pct"] for _, _, p in _active(target, defs) if p["part"] == "sturdy"], default=0)
    if took != 100:
        amount = int(amount * took / 100)
    return max(0, amount)


def start_of_turn(statuses: dict[str, int], defs: Defs = None) -> dict[str, Any]:
    """Harm, mending and Guard that come at the start of a turn, whether the turn is lost,
    then fading. Returns {"lost": [(name, hp)], "mended": hp, "guard": n, "skip": name|None}."""
    out = _ticks(statuses, defs, "start")
    skip = next((k for k, _, p in _active(statuses, defs) if p["part"] == "lose_turn"), None)
    out["skip"] = skip
    if skip:
        statuses.pop(skip, None)
        statuses[STEADY] = 2
    _fade(statuses, defs, "start")
    return out


def end_of_turn(statuses: dict[str, int], defs: Defs = None) -> dict[str, Any]:
    out = _ticks(statuses, defs, "end")
    _fade(statuses, defs, "end")
    if statuses.get(STEADY):
        statuses[STEADY] -= 1
    _tidy(statuses)
    return out


def _ticks(statuses: dict[str, int], defs: Defs, when: str) -> dict[str, Any]:
    out: dict[str, Any] = {"lost": [], "mended": 0, "guard": 0}
    for name, stacks, p in list(_active(statuses, defs)):
        if p["part"] == "hurt" and p.get("when", "start") == when:
            out["lost"].append((name, stacks))
        elif when == "start" and p["part"] == "mend":
            out["mended"] += stacks
        elif when == "start" and p["part"] == "shield":
            out["guard"] += stacks
    return out


def _fade(statuses: dict[str, int], defs: Defs, when: str) -> None:
    for name in [k for k in statuses if not k.startswith("_")]:
        d = lookup(name, defs)
        if not d or d["fades"]["when"] != when:
            continue
        how = d["fades"]["how"]
        if how == "one":
            statuses[name] -= 1
        elif how == "half":
            statuses[name] //= 2
        elif how == "all":
            statuses[name] = 0
    _tidy(statuses)


def lost_total(tick: dict[str, Any]) -> int:
    return sum(n for _, n in tick["lost"])


def _tidy(statuses: dict[str, int]) -> None:
    for k in [k for k, v in statuses.items() if v <= 0]:
        del statuses[k]


def word(name: str, defs: Defs = None) -> str:
    d = lookup(name, defs)
    return d["word"] if d else name


def describe(statuses: dict[str, Any], defs: Defs = None) -> list[dict[str, Any]]:
    """For the UI: name, stacks and what it does."""
    out = []
    for k, v in statuses.items():
        if k.startswith("_"):
            continue
        d = lookup(k, defs)
        out.append({"name": d["name"] if d and k not in BASE else k, "stacks": v,
                    "text": (d.get("text") or rules_text(d)) if d else "",
                    "kind": d["kind"] if d else "debuff"})  # fmt: skip
    return out


# ---- after the fight -------------------------------------------------------------------------


def lingering(statuses: dict[str, int], defs: Defs = None) -> dict[str, dict[str, Any]]:
    """What stays on a hero after the fight: {id: {name, until, checks}}."""
    out = {}
    for k, v in statuses.items():
        d = lookup(k, defs)
        if k.startswith("_") or v <= 0 or not d or not d.get("linger"):
            continue
        out[k] = {"name": d["name"], "until": d["linger"], "checks": part_total({k: v}, "checks", defs),
                  "text": d.get("text") or rules_text(d)}  # fmt: skip
    return out


def check_bonus(sheet: dict[str, Any]) -> int:
    return sum(int(x.get("checks", 0)) for x in (sheet.get("lingering") or {}).values())


def rest(sheet: dict[str, Any], long: bool) -> list[str]:
    """A rest ends lingering statuses (a short rest only those that end on one)."""
    held = sheet.get("lingering") or {}
    gone = [k for k, x in held.items() if long or x.get("until") == "short"]
    for k in gone:
        held.pop(k)
    return gone
