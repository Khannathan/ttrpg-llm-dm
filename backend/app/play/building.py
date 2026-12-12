"""Building: holdings a hero owns, and what they build on them.

With the "Building and guilds" add-on a hero can:

* found a **village** on an empty land hex (``FOUND_COST`` gold; nothing within
  ``CLEAR_RADIUS`` hexes). In a faction's land the ruler must like them (affinity
  ``RULER_AT``+) and takes its tax every day. A village holds ``VILLAGE_CAP`` buildings and
  needs no guild (cities, with no cap, come with guilds);
* buy a **plot** in an existing town (``PLOT_PRICE`` by size; the town must not dislike
  them), with room for ``PLOT_CAP`` buildings.

Buildings come from a fixed list (``TYPES``) with upgrade levels. Each level costs gold,
wood and metal from the hero's pack and workers, and takes game days on the world clock.
Workers are the hero's manpower on the building job (with the Manpower add-on) or day
labourers hired for gold. The founder names their village; buildings take its name.

What they do: houses grow the village (new townsfolk are written on the next visit) and
bring custom; farms bring in rations; the hero's own stables keep 3/5/8/12 mounts
rent-free; storehouses hold rations and goods; watchtowers defend against raids (armies
stage); shops run a light business: the hero stocks them from their pack, sets the
price, staffs them, and reads a daily sales report. Sales go straight to the purse and
show in upkeep with every other daily cost: building upkeep, the ruler's tax, staff.
"""

from __future__ import annotations

import random
import uuid
from typing import Any

from app.play import clock as clk

META = "holdings"
FOUND_COST = 200
CLEAR_RADIUS = 2
RULER_AT = 15
TOWN_AT = 0
VILLAGE_CAP = 10
PLOT_CAP = 3
PLOT_PRICE = {"hamlet": 100, "outpost": 100, "village": 150, "town": 400, "fortress": 400, "city": 1000}
LABOUR_GOLD = 6  # a day labourer for one level of work, without manpower
UPKEEP_PER_LEVEL = 1  # gold a day for each building level
TAX_PER_LEVEL = 20  # the ruler's tax: rate * this, a day, for each building level
STAFF_WAGE = 2  # hired staff a day, without manpower
STABLE_ROOM = (0, 3, 5, 8, 12)
FARM_RATIONS = 3  # a day, per level
STORE_ROOM = 150  # per storehouse level
MAX_STOCK = 20  # lots on a shop's shelves
TRAFFIC = {"hamlet": 0.2, "outpost": 0.2, "village": 0.3, "town": 0.45, "fortress": 0.4, "city": 0.6}
REPORT_DAYS = 7
TYPES: dict[str, dict[str, Any]] = {
    "house": {"label": "Houses", "max": 3, "gold": 60, "wood": 6, "metal": 0, "workers": 3, "days": 1, "plot": False,
              "text": "Room for more people: the village grows and draws more custom."},
    "farm": {"label": "Farm", "max": 3, "gold": 50, "wood": 4, "metal": 0, "workers": 2, "days": 1, "plot": False, "staff": 1,
             "text": "Brings in {n} rations a day."},
    "stables": {"label": "Stables", "max": 4, "gold": 80, "wood": 8, "metal": 2, "workers": 3, "days": 1, "plot": True,
                "text": "Keeps {n} of your mounts, rent-free."},
    "shop": {"label": "Shop", "max": 3, "gold": 100, "wood": 6, "metal": 2, "workers": 3, "days": 2, "plot": True, "staff": 1,
             "text": "Sells what you stock, at your price: {n} sales a day at most."},
    "storehouse": {"label": "Storehouse", "max": 3, "gold": 70, "wood": 6, "metal": 1, "workers": 2, "days": 1, "plot": True,
                   "text": "Holds {n} rations and goods from your farms."},
    "watchtower": {"label": "Watchtower", "max": 3, "gold": 90, "wood": 4, "metal": 4, "workers": 3, "days": 2, "plot": False,
                   "text": "Defence {n} against raids."},
    "shipyard": {"label": "Shipyard", "max": 1, "gold": 250, "wood": 20, "metal": 6, "workers": 6, "days": 3, "plot": False,
                 "water": True, "text": "Builds ships for less than a port sells them (app/play/ships.py)."},
    # A guild's city only (app/play/guilds.py):
    "walls": {"label": "Walls", "max": 4, "gold": 200, "wood": 10, "metal": 10, "workers": 6, "days": 3, "plot": False,
              "city": True, "text": "Defence {n} against raids."},
    "guild_hall": {"label": "Guild hall", "max": 3, "gold": 300, "wood": 12, "metal": 6, "workers": 6, "days": 3, "plot": False,
                   "city": True, "text": "Seat of the guild: +{n}0% guild renown from quests."},
}  # fmt: skip
CITY_CAP = 999
WALL_DEFENCE = 3


class BuildError(ValueError):
    pass


# ---- holdings ---------------------------------------------------------------------------


def all_(store: Any) -> dict[str, dict[str, Any]]:
    return dict(store.get_world_meta(META) or {})


def _save(store: Any, h: dict[str, Any]) -> None:
    hs = all_(store)
    hs[h["id"]] = h
    store.set_world_meta(META, hs)


def mine(store: Any, hero_id: str) -> list[dict[str, Any]]:
    return [h for h in all_(store).values() if h["owner"] == hero_id]


def at(store: Any, settlement_id: str | None, hero_id: str | None = None) -> dict[str, Any] | None:
    """The hero's holding in this settlement (their village, or their plot in a town)."""
    if not settlement_id:
        return None
    return next(
        (h for h in all_(store).values() if h["settlement_id"] == settlement_id and (hero_id is None or h["owner"] == hero_id)),
        None,
    )


def cap(h: dict[str, Any]) -> int:
    return {"village": VILLAGE_CAP, "city": CITY_CAP}.get(h["kind"], PLOT_CAP)


def site_problem(store: Any, hex_: Any) -> str:
    """Why a village can't be founded here ('' if it can)."""
    from app.worldgen.hexmap import ANY_WATER, hex_distance

    if not hex_:
        return "Stand where you want to build"
    cell = (store.get_hexes([tuple(hex_)]) or [None])[0]
    if not cell or cell.get("terrain") in ANY_WATER or cell.get("terrain") == "mountains":
        return "You can't build on this ground"
    for kind in ("settlement", "poi"):
        for e in store.list_entities(kind):
            there = e["data"].get("hex")
            if there and hex_distance(tuple(there), tuple(hex_)) <= CLEAR_RADIUS:
                return f"Too close to {e['name']}: build at least {CLEAR_RADIUS + 1} hexes from any place"
    return ""


def ruler_here(store: Any, region_id: str | None) -> dict[str, Any] | None:
    from app.play import lands

    return lands.ruler_of(store, region_id)


def found(store: Any, sheet: dict[str, Any], hex_: Any, name: str) -> dict[str, Any]:
    from app.play import reputation as rep_

    problem = site_problem(store, hex_)
    if problem:
        raise BuildError(problem)
    name = " ".join(str(name).split())[:40]
    if len(name) < 2:
        raise BuildError("Give your village a name")
    cell = store.get_hexes([tuple(hex_)])[0]
    region_id = cell.get("region_id")
    ruler = ruler_here(store, region_id)
    if ruler and int(rep_.standing(store, ruler["id"])["affinity"]) < RULER_AT:
        raise BuildError(f"{ruler['name']} rules this land and won't let you build until they think well of you")
    if int(sheet.get("gold", 0)) < FOUND_COST:
        raise BuildError(f"Founding a village costs {FOUND_COST} gold")
    sheet["gold"] = int(sheet["gold"]) - FOUND_COST
    day = int(clk.read(store)["day"])
    region = store.get_entity(region_id) if region_id else None
    races = [r["id"] for r in store.list_entities("race") if r["id"] == (sheet.get("race") or {}).get("id")]
    sid = store.put_entity(
        "settlement",
        name,
        {
            "kind": "hamlet",
            "hex": list(hex_),
            "region_id": region_id,
            "ruling_faction_id": ruler["id"] if ruler else None,
            "description": f"A new village founded by {sheet['name']}"
            + (f" in {region['name']}" if region else "")
            + ".",
            "race_ids": races,
            "population": 10,
            "owner": sheet["id"],
            "player_built": True,
        },
    )
    h = {
        "id": f"hold:{uuid.uuid4().hex[:8]}",
        "owner": sheet["id"],
        "owner_name": sheet["name"],
        "kind": "village",
        "name": name,
        "settlement_id": sid,
        "hex": list(hex_),
        "region_id": region_id,
        "founded_day": day,
        "day": day,
        "buildings": [],
        "store": {},
    }
    _save(store, h)
    from app.play import chronicle as chron

    chron.town_founded(store, name, list(hex_))
    store.add_lore(
        name,
        "settlement",
        f"{name} is a village founded by {sheet['name']} on day {day}"
        + (f", in {region['name']}" if region else "")
        + (f", under the rule of {ruler['name']}" if ruler else "")
        + ".",
        entity_id=sid,
        tags=["settlement", "player-built"],
    )
    return h


def buy_plot(store: Any, sheet: dict[str, Any], town: dict[str, Any]) -> dict[str, Any]:
    from app.play import reputation as rep_

    if town["data"].get("player_built"):
        raise BuildError("Build in your own village directly")
    if at(store, town["id"], sheet["id"]):
        raise BuildError(f"You already own a plot in {town['name']}")
    if rep_.town_standing(store, town) < TOWN_AT:
        raise BuildError(f"{town['name']} won't sell land to someone it dislikes")
    price = PLOT_PRICE.get(town["data"].get("kind", "village"), 150)
    if int(sheet.get("gold", 0)) < price:
        raise BuildError(f"A plot here costs {price} gold")
    sheet["gold"] = int(sheet["gold"]) - price
    day = int(clk.read(store)["day"])
    h = {
        "id": f"hold:{uuid.uuid4().hex[:8]}",
        "owner": sheet["id"],
        "owner_name": sheet["name"],
        "kind": "plot",
        "name": f"{sheet['name']}'s plot in {town['name']}",
        "settlement_id": town["id"],
        "hex": town["data"].get("hex"),
        "region_id": town["data"].get("region_id"),
        "founded_day": day,
        "day": day,
        "buildings": [],
        "store": {},
    }
    _save(store, h)
    return h


# ---- building ----------------------------------------------------------------------------


def cost(kind: str, level: int) -> dict[str, int]:
    t = TYPES[kind]
    return {k: int(t[k]) * level for k in ("gold", "wood", "metal", "workers", "days")}


def _materials(sheet: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    want = {"wood": "woods", "metal": "metals"}[kind]
    return [i for i in sheet.get("inventory") or [] if (i.get("material") or {}).get("kind") == want]


def held(sheet: dict[str, Any], kind: str) -> int:
    return sum(int(i.get("qty", 1)) for i in _materials(sheet, kind))


def _use(sheet: dict[str, Any], kind: str, n: int) -> None:
    from app.rules import items as itm

    for item in list(_materials(sheet, kind)):
        if n <= 0:
            return
        k = min(n, int(item.get("qty", 1)))
        itm.remove_item(sheet, item["id"], k)
        n -= k


def workers_free(store: Any, sheet: dict[str, Any]) -> int | None:
    """Manpower on the building job not already at work (None without the Manpower add-on)."""
    from app.worldgen.settings import addon_on

    if not addon_on(store, "manpower"):
        return None
    on_job = int(((sheet.get("manpower") or {}).get("jobs") or {}).get("building", 0))
    busy = sum(int(b["work"]["workers"]) for h in mine(store, sheet["id"]) for b in h["buildings"] if b.get("work"))
    return on_job - busy


def start(store: Any, sheet: dict[str, Any], h: dict[str, Any], kind: str, building_id: str = "") -> dict[str, Any]:
    """Begin a new building, or the next level of one."""
    if kind not in TYPES:
        raise BuildError("No such building")
    t = TYPES[kind]
    if t.get("city") and h["kind"] != "city":
        raise BuildError(f"Only a guild's city can raise {t['label'].lower()}")
    if t.get("water"):
        from app.play import ships

        if not ships.touches_water(store, h["hex"]):
            raise BuildError(f"A {t['label'].lower()} must stand by the water")
    if h["kind"] == "plot" and not t["plot"]:
        raise BuildError(f"A town plot has no room for {t['label'].lower()}: build that in a village of your own")
    if building_id:
        b = next((x for x in h["buildings"] if x["id"] == building_id), None)
        if not b:
            raise BuildError("No such building here")
        if b.get("work"):
            raise BuildError("Work is already under way there")
        if int(b["level"]) >= int(t["max"]):
            raise BuildError("It's as big as it gets")
        level = int(b["level"]) + 1
    else:
        if len(h["buildings"]) >= cap(h):
            raise BuildError(f"No room: {cap(h)} buildings at most here" + (" (a guild's city has no cap)" if h["kind"] == "village" else ""))
        b = None
        level = 1
    c = cost(kind, level)
    if held(sheet, "wood") < c["wood"] or held(sheet, "metal") < c["metal"]:
        raise BuildError(f"That takes {c['wood']} wood and {c['metal']} metal from your pack")
    free = workers_free(store, sheet)
    labour = 0
    if free is None:
        labour = c["workers"] * LABOUR_GOLD
    elif free < c["workers"]:
        raise BuildError(f"That needs {c['workers']} of your people on the building job; {max(0, free)} are free")
    if int(sheet.get("gold", 0)) < c["gold"] + labour:
        raise BuildError(f"That costs {c['gold'] + labour} gold" + (f" ({labour} of it for labourers)" if labour else ""))
    sheet["gold"] = int(sheet["gold"]) - c["gold"] - labour
    _use(sheet, "wood", c["wood"])
    _use(sheet, "metal", c["metal"])
    day = int(clk.read(store)["day"])
    if b is None:
        b = {"id": f"b:{uuid.uuid4().hex[:8]}", "type": kind, "level": 0, "name": f"{h['name'].split(chr(39))[0]} {t['label']}"}
        if kind == "shop":
            b["shop"] = {"stock": [], "markup": 1.2, "report": []}
        h["buildings"].append(b)
    b["work"] = {"to": level, "until": day + c["days"], "workers": c["workers"] if free is not None else 0}
    _save(store, h)
    return b


def power(h: dict[str, Any], kind: str) -> int:
    """Sum of finished levels of one building type in a holding."""
    return sum(int(b["level"]) for b in h["buildings"] if b["type"] == kind)


def effect(kind: str, level: int) -> int:
    if kind == "farm":
        return FARM_RATIONS * level
    if kind == "stables":
        return STABLE_ROOM[min(level, len(STABLE_ROOM) - 1)]
    if kind == "shop":
        return 3 * level
    if kind == "storehouse":
        return STORE_ROOM * level
    if kind == "walls":
        return WALL_DEFENCE * level
    return level


def describe(kind: str, level: int) -> str:
    return TYPES[kind]["text"].format(n=effect(kind, max(1, level)))


def defence(h: dict[str, Any]) -> int:
    """Watchtowers' share of a holding's defence (walls, guild favours and the army add to
    it: ``guilds.defence``)."""
    return power(h, "watchtower")


def _defence(store: Any, h: dict[str, Any], sheet: dict[str, Any]) -> int:
    from app.play import guilds

    return guilds.defence(store, h, sheet)


# ---- the hero's own stables ------------------------------------------------------------


def stable_room(store: Any, sheet: dict[str, Any], settlement_id: str | None) -> int:
    """Mounts the hero's own stables in this settlement keep (0: none)."""
    h = at(store, settlement_id, sheet.get("id"))
    if not h:
        return 0
    return sum(effect("stables", int(b["level"])) for b in h["buildings"] if b["type"] == "stables")


# ---- shops -------------------------------------------------------------------------------


def stock(sheet: dict[str, Any], h: dict[str, Any], building_id: str, item_id: str, qty: int | None = None) -> dict[str, Any]:
    from app.rules import items as itm

    b = _shop(h, building_id)
    if len(b["shop"]["stock"]) >= MAX_STOCK:
        raise BuildError("The shelves are full")
    item = next((i for i in sheet.get("inventory", []) if i["id"] == item_id), None)
    if not item:
        raise BuildError("You don't have that")
    if item.get("equipped"):
        raise BuildError("Take it off first")
    if item.get("bound"):
        raise BuildError("That's bound to you: it can't be sold")
    taken = itm.remove_item(sheet, item_id, qty or item["qty"])
    b["shop"]["stock"].append(dict(taken, equipped=False))
    return taken


def unstock(sheet: dict[str, Any], h: dict[str, Any], building_id: str, item_id: str) -> dict[str, Any]:
    from app.rules import items as itm

    b = _shop(h, building_id)
    item = next((i for i in b["shop"]["stock"] if i["id"] == item_id), None)
    if not item:
        raise BuildError("That isn't on the shelves")
    b["shop"]["stock"].remove(item)
    itm.add_item(sheet, item)
    return item


def set_markup(h: dict[str, Any], building_id: str, markup: float) -> float:
    b = _shop(h, building_id)
    b["shop"]["markup"] = round(max(0.5, min(2.0, float(markup))), 2)
    return b["shop"]["markup"]


def _shop(h: dict[str, Any], building_id: str) -> dict[str, Any]:
    b = next((x for x in h["buildings"] if x["id"] == building_id and x["type"] == "shop"), None)
    if not b:
        raise BuildError("No such shop")
    if int(b["level"]) < 1:
        raise BuildError("It isn't built yet")
    return b


def traffic(store: Any, h: dict[str, Any]) -> float:
    from app.play import guilds

    g = guilds.all_(store).get(h.get("guild_id") or "")
    if h["kind"] in ("village", "city"):
        return 0.15 + 0.05 * power(h, "house") + guilds.buff(g, "market")
    town = store.get_entity(h["settlement_id"])
    return TRAFFIC.get(((town or {}).get("data") or {}).get("kind", "village"), 0.3)


def staff_needed(store: Any, hero_id: str) -> int:
    return sum(int(b["level"]) * int(TYPES[b["type"]].get("staff", 0)) for h in mine(store, hero_id) for b in h["buildings"])


def staffing(store: Any, sheet: dict[str, Any]) -> float:
    """Share of the staff your shops and farms need that they have (1.0 without manpower:
    staff are hired, and their wages show in upkeep)."""
    from app.worldgen.settings import addon_on

    need = staff_needed(store, sheet["id"])
    if not need or not addon_on(store, "manpower"):
        return 1.0
    have = int(((sheet.get("manpower") or {}).get("jobs") or {}).get("staffing", 0))
    return min(1.0, have / need)


def _sell_day(rng: random.Random, b: dict[str, Any], flow: float, ratio: float, day: int) -> int:
    shop = b["shop"]
    markup = float(shop.get("markup", 1.0))
    p = max(0.0, min(0.95, flow * (1.6 - markup) / 0.6 * ratio * (1 + 0.25 * (int(b["level"]) - 1))))
    room = effect("shop", int(b["level"]))
    sold: list[dict[str, Any]] = []
    gold = 0
    for item in list(shop["stock"]):
        n = 0
        while room > 0 and int(item.get("qty", 1)) - n > 0 and rng.random() < p:
            n += 1
            room -= 1
        if not n:
            continue
        price = max(1, round(int(item.get("price", 1)) * markup))
        gold += price * n
        sold.append({"name": item["name"], "qty": n, "gold": price * n})
        if n >= int(item.get("qty", 1)):
            shop["stock"].remove(item)
        else:
            item["qty"] = int(item["qty"]) - n
    shop["report"] = ([{"day": day, "sold": sold, "gold": gold}] + list(shop.get("report") or []))[:REPORT_DAYS]
    return gold


def settle(store: Any, sheet: dict[str, Any], day: int, rng: random.Random | None = None) -> list[str]:
    """Each game day since the last, for every holding of the hero: finish work, bring in
    the farms' rations, run the shops. Shop sales go to the purse. Returns log lines."""
    rng = rng or random.Random()
    lines: list[str] = []
    ratio = staffing(store, sheet)
    for h in mine(store, sheet["id"]):
        last = int(h.get("day", day))
        if day <= last:
            continue
        flow = traffic(store, h)
        earned = 0
        for d in range(last + 1, day + 1):
            for b in h["buildings"]:
                w = b.get("work")
                if w and int(w["until"]) <= d:
                    b["level"] = int(w["to"])
                    b["work"] = None
                    lines.append(f"Work is done in {h['name']}: {b['name']} (level {b['level']}).")
                    if b["type"] == "house" and h["kind"] == "village":
                        _grow(store, h)
            farm = sum(effect("farm", int(b["level"])) for b in h["buildings"] if b["type"] == "farm")
            if farm:
                room = store_room(h) - sum(int(v) for v in h["store"].values())
                h["store"]["Rations"] = int(h["store"].get("Rations", 0)) + max(0, min(room, int(farm * ratio)))
            for b in h["buildings"]:
                if b["type"] == "shop" and int(b["level"]) >= 1:
                    earned += _sell_day(rng, b, flow, ratio, d)
        h["day"] = day
        if earned:
            sheet["gold"] = int(sheet.get("gold", 0)) + earned
            lines.append(f"Your shop{'s' if sum(1 for b in h['buildings'] if b['type'] == 'shop') > 1 else ''} in {h['name']} took {earned} gold.")
        _save(store, h)
    return lines


def store_room(h: dict[str, Any]) -> int:
    return 20 + sum(effect("storehouse", int(b["level"])) for b in h["buildings"] if b["type"] == "storehouse")


def collect(sheet: dict[str, Any], h: dict[str, Any]) -> int:
    from app.rules import items as itm

    n = int(h["store"].pop("Rations", 0))
    if n:
        itm.add_item(sheet, itm.make_item("rations", source=h["name"], qty=n))
    return n


def _grow(store: Any, h: dict[str, Any]) -> None:
    """A new house: more people, and townsfolk written on the next visit."""
    from app.worldgen.pipeline import PENDING

    town = store.get_entity(h["settlement_id"])
    if not town:
        return
    data = dict(town["data"])
    data["population"] = int(data.get("population", 10)) + 15
    houses = power(h, "house")
    if houses >= 6:
        data["kind"] = "village"  # big enough for a market of its own
    data[PENDING] = True
    store.put_entity("settlement", town["name"], data, town["id"])


# ---- upkeep --------------------------------------------------------------------------------


def upkeep_lines(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    from app.play import lands
    from app.worldgen.settings import addon_on

    out = []
    for h in mine(store, sheet["id"]):
        levels = sum(int(b["level"]) for b in h["buildings"])
        if levels:
            out.append({"label": f"Upkeep of {h['name']}", "amount": -levels * UPKEEP_PER_LEVEL})
            ruler = ruler_here(store, h.get("region_id"))
            tax = round(lands.tax(ruler) * TAX_PER_LEVEL * levels)
            if tax:
                out.append({"label": f"{ruler['name']}'s tax on {h['name']}", "amount": -tax})
        last = [r for b in h["buildings"] if b["type"] == "shop" for r in (b.get("shop") or {}).get("report", [])[:1]]
        sales = sum(int(r["gold"]) for r in last)
        if sales:  # paid day by day as it happens: shown here, not paid again by upkeep
            out.append({"label": f"Shop sales in {h['name']} (last day)", "amount": sales, "settled": True})
    need = staff_needed(store, sheet["id"])
    if need and not addon_on(store, "manpower"):
        out.append({"label": "Hired staff", "amount": -need * STAFF_WAGE})
    return out


def view(store: Any, sheet: dict[str, Any], here: dict[str, Any] | None, hex_: Any) -> dict[str, Any]:
    day = int(clk.read(store)["day"])
    holding = at(store, here["id"], sheet["id"]) if here else None
    region_id = (store.get_hexes([tuple(hex_)]) or [{}])[0].get("region_id") if hex_ else None
    ruler = ruler_here(store, region_id)

    def b_view(h: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        t = TYPES[b["type"]]
        lvl = int(b["level"])
        nxt = cost(b["type"], lvl + 1) if lvl < int(t["max"]) else None
        return {
            **{k: b[k] for k in ("id", "type", "name", "level")},
            "label": t["label"],
            "max": t["max"],
            "text": describe(b["type"], lvl) if lvl else "",
            "work": dict(b["work"], days_left=max(0, int(b["work"]["until"]) - day)) if b.get("work") else None,
            "next": nxt,
            "next_text": describe(b["type"], lvl + 1) if nxt else "",
            "shop": b.get("shop"),
        }

    return {
        "holdings": [
            {
                **{k: h[k] for k in ("id", "kind", "name", "settlement_id", "hex")},
                "here": bool(holding and holding["id"] == h["id"]),
                "cap": cap(h),
                "buildings": [b_view(h, b) for b in h["buildings"]],
                "store": h["store"],
                "store_room": store_room(h),
                "defence": _defence(store, h, sheet),
                "traffic": round(traffic(store, h), 2),
            }
            for h in mine(store, sheet["id"])
        ],
        "here": holding["id"] if holding else None,
        "town": here["name"] if here and not here["data"].get("player_built") else None,
        "plot_price": PLOT_PRICE.get(here["data"].get("kind", "village"), 150) if here else None,
        "site": site_problem(store, hex_) if not here else "Not inside a settlement",
        "ruler": ruler["name"] if ruler else None,
        "found_cost": FOUND_COST,
        "types": [
            {"id": k, "label": t["label"], "plot": t["plot"], "city": bool(t.get("city")), "max": t["max"],
             "first": cost(k, 1), "text": describe(k, 1)}  # fmt: skip
            for k, t in TYPES.items()
        ],
        "wood": held(sheet, "wood"),
        "metal": held(sheet, "metal"),
        "workers_free": workers_free(store, sheet),
        "labour_gold": LABOUR_GOLD,
        "staffing": round(staffing(store, sheet), 2),
        "staff_needed": staff_needed(store, sheet["id"]),
    }
