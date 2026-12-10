"""Guilds and cities.

With the "Building and guilds" add-on, players found guilds (``FOUND_COST`` gold, in a
town). A guild has:

* ranks (``RANKS``): the leader and officers invite, promote and take from the bank;
  members take from the vault; recruits only give;
* a bank of gold and a vault for equipment;
* a manpower pool that members donate people to (Manpower add-on);
* guild renown, earned by guild quests, spent on city favours (``CITY_BUFFS``);
* guild quests, three a day: deliver goods to the guild, or muster people from the pool
  for some days (manpower requirements).

A guild leader can charter one of their villages as the guild's **city**: no building
cap, walls and a guild hall (``building.TYPES`` marked "city"). A city has moderate management:
population (from houses), happiness and a tax rate the owner sets; taxes are daily
income, high taxes make people unhappy, unhappy cities shrink and happy ones grow.

Raids test every village and city's defences (watchtowers, walls, the army job, guild
favours). A lost raid costs stores and happiness and damages a building; only with
"towns can fall" (world setting) can a raid tear a building down entirely.
"""

from __future__ import annotations

import random
import uuid
from typing import Any

from app.play import building as bld
from app.play import clock as clk

META = "guilds"
FOUND_COST = 500
RANKS = ("leader", "officer", "member", "recruit")
QUESTS_PER_DAY = 3
CITY_BUFFS: dict[str, dict[str, Any]] = {
    "tithe": {"label": "Tithe", "per_rank": 0.1, "text": "+{p}% city taxes"},
    "walls": {"label": "Strong walls", "per_rank": 2, "text": "+{n} defence"},
    "market": {"label": "Busy market", "per_rank": 0.05, "text": "+{p}% shop custom"},
    "hearth": {"label": "Hearth and feast", "per_rank": 3, "text": "+{n} happiness"},
}
BUFF_MAX = 5
BUFF_COST = 40  # renown per rank, times the rank
CITY_CAP = 999
TAX_MAX = 20  # percent
TAX_GOLD = 0.05  # gold per person per tax percent per day
RAID_ODDS = 0.04  # a day, per village or city
RAID_BASE = 3


class GuildError(ValueError):
    pass


def all_(store: Any) -> dict[str, dict[str, Any]]:
    return dict(store.get_world_meta(META) or {})


def save(store: Any, g: dict[str, Any]) -> None:
    gs = all_(store)
    gs[g["id"]] = g
    store.set_world_meta(META, gs)


def of_hero(store: Any, hero_id: str) -> dict[str, Any] | None:
    return next((g for g in all_(store).values() if hero_id in g["members"]), None)


def rank_of(g: dict[str, Any], hero_id: str) -> str:
    return g["members"].get(hero_id, {}).get("rank", "")


def _at_least(g: dict[str, Any], hero_id: str, rank: str) -> bool:
    r = rank_of(g, hero_id)
    return bool(r) and RANKS.index(r) <= RANKS.index(rank)


def _need(g: dict[str, Any], hero_id: str, rank: str, what: str) -> None:
    if not _at_least(g, hero_id, rank):
        raise GuildError(f"Only a guild {rank} or higher can {what}")


def found(store: Any, sheet: dict[str, Any], name: str, town: dict[str, Any]) -> dict[str, Any]:
    if of_hero(store, sheet["id"]):
        raise GuildError("Leave your guild first")
    name = " ".join(str(name).split())[:40]
    if len(name) < 3:
        raise GuildError("Give your guild a name")
    if any(g["name"].lower() == name.lower() for g in all_(store).values()):
        raise GuildError("A guild of that name already exists")
    if int(sheet.get("gold", 0)) < FOUND_COST:
        raise GuildError(f"Founding a guild costs {FOUND_COST} gold")
    sheet["gold"] = int(sheet["gold"]) - FOUND_COST
    g = {
        "id": f"guild:{uuid.uuid4().hex[:8]}",
        "name": name,
        "founded_in": town["name"],
        "founded_day": int(clk.read(store)["day"]),
        "members": {sheet["id"]: {"name": sheet["name"], "rank": "leader"}},
        "invites": [],
        "bank": 0,
        "vault": [],
        "manpower": 0,
        "renown": 0,
        "renown_spent": 0,
        "buffs": {},
        "quests": {"day": None, "list": []},
        "city": None,
        "log": [],
    }
    save(store, g)
    return g


def note(g: dict[str, Any], text: str, day: int) -> None:
    g["log"] = ([{"day": day, "text": text}] + list(g.get("log") or []))[:20]


def invite(store: Any, g: dict[str, Any], by: str, hero: dict[str, Any]) -> None:
    _need(g, by, "officer", "invite")
    if of_hero(store, hero["id"]):
        raise GuildError(f"{hero['name']} is already in a guild")
    if hero["id"] not in g["invites"]:
        g["invites"].append(hero["id"])


def join(store: Any, sheet: dict[str, Any], guild_id: str) -> dict[str, Any]:
    g = all_(store).get(guild_id)
    if not g or sheet["id"] not in g["invites"]:
        raise GuildError("You haven't been invited")
    if of_hero(store, sheet["id"]):
        raise GuildError("Leave your guild first")
    g["invites"].remove(sheet["id"])
    g["members"][sheet["id"]] = {"name": sheet["name"], "rank": "recruit"}
    return g


def leave(store: Any, g: dict[str, Any], hero_id: str) -> bool:
    """Leave; the last member out disbands the guild (its vault goes back to them). Returns
    True if the guild was disbanded."""
    if rank_of(g, hero_id) == "leader" and len(g["members"]) > 1:
        raise GuildError("Hand the lead to someone else first")
    del g["members"][hero_id]
    if not g["members"]:
        gs = all_(store)
        gs.pop(g["id"], None)
        store.set_world_meta(META, gs)
        return True
    return False


def set_rank(g: dict[str, Any], by: str, hero_id: str, rank: str) -> None:
    if rank not in RANKS or hero_id not in g["members"]:
        raise GuildError("No such member or rank")
    _need(g, by, "officer", "change ranks")
    if rank == "leader":
        _need(g, by, "leader", "hand over the lead")
        g["members"][by]["rank"] = "officer"
    elif RANKS.index(rank) <= RANKS.index(rank_of(g, by)) and rank_of(g, by) != "leader":
        raise GuildError("You can't raise someone to your own rank")
    g["members"][hero_id]["rank"] = rank


# ---- bank, vault, manpower ---------------------------------------------------------------


def deposit_gold(g: dict[str, Any], sheet: dict[str, Any], n: int) -> int:
    n = max(1, min(int(n), int(sheet.get("gold", 0))))
    if int(sheet.get("gold", 0)) < 1:
        raise GuildError("Your purse is empty")
    sheet["gold"] = int(sheet["gold"]) - n
    g["bank"] = int(g["bank"]) + n
    return n


def withdraw_gold(g: dict[str, Any], sheet: dict[str, Any], n: int) -> int:
    _need(g, sheet["id"], "officer", "take from the bank")
    n = max(1, min(int(n), int(g["bank"])))
    if int(g["bank"]) < 1:
        raise GuildError("The bank is empty")
    g["bank"] = int(g["bank"]) - n
    sheet["gold"] = int(sheet.get("gold", 0)) + n
    return n


def vault_in(g: dict[str, Any], sheet: dict[str, Any], item_id: str) -> dict[str, Any]:
    from app.rules import items as itm

    item = next((i for i in sheet.get("inventory", []) if i["id"] == item_id), None)
    if not item:
        raise GuildError("You don't have that")
    if item.get("equipped"):
        raise GuildError("Take it off first")
    if item.get("bound"):
        raise GuildError("That's bound to you")
    taken = itm.remove_item(sheet, item_id, item["qty"])
    g["vault"].append(dict(taken, equipped=False, given_by=sheet["name"]))
    return taken


def vault_out(g: dict[str, Any], sheet: dict[str, Any], item_id: str) -> dict[str, Any]:
    from app.rules import items as itm

    _need(g, sheet["id"], "member", "take from the vault")
    item = next((i for i in g["vault"] if i["id"] == item_id), None)
    if not item:
        raise GuildError("That isn't in the vault")
    g["vault"].remove(item)
    item.pop("given_by", None)
    itm.add_item(sheet, item)
    return item


def donate_people(g: dict[str, Any], sheet: dict[str, Any], n: int) -> int:
    from app.play import manpower as mp

    m = mp.of(sheet)
    n = max(1, int(n))
    if mp.idle(sheet) < n or int(m["people"]) < n:
        raise GuildError(f"You have {min(mp.idle(sheet), int(m['people']))} idle people to give")
    m["people"] = int(m["people"]) - n
    g["manpower"] = int(g["manpower"]) + n
    return n


# ---- guild quests --------------------------------------------------------------------------


def quests(g: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """Today's guild quests (new ones each day)."""
    q = g.setdefault("quests", {"day": None, "list": []})
    if q.get("day") != day:
        rng = random.Random(f"{g['id']}:{day}")
        size = 1 + len(g["members"]) // 2
        out = []
        for i in range(QUESTS_PER_DAY):
            kind = rng.choice(("deliver", "deliver", "muster", "war"))
            if kind == "deliver":
                good = rng.choice(("rations", "wood", "metal"))
                n = rng.randint(8, 20) * size
                out.append({"id": f"gq:{day}:{i}", "kind": "deliver", "good": good, "n": n, "renown": 10 + n,
                            "gold": n * 3, "text": f"Deliver {n} {good} to the guild stores", "done": False})  # fmt: skip
            elif kind == "war":
                from app.play import armies

                foe = rng.randint(*armies.WAR_BAND) * size
                out.append({"id": f"gq:{day}:{i}", "kind": "war", "foe": foe, "renown": 20 + foe // 2, "gold": foe * 5,
                            "text": f"Break a rival war band (strength about {foe}) with your army", "done": False})  # fmt: skip
            else:
                n = rng.randint(5, 15) * size
                days = rng.randint(1, 3)
                out.append({"id": f"gq:{day}:{i}", "kind": "muster", "n": n, "days": days, "renown": 8 * n // 5 + 10 * days,
                            "gold": n * 4 * days, "text": f"Muster {n} of the guild's people for {days} day(s)", "done": False})  # fmt: skip
        g["quests"] = {"day": day, "list": out}
    return g["quests"]["list"]


def _hall_bonus(store: Any, g: dict[str, Any]) -> float:
    h = city_of(store, g)
    return 1 + 0.1 * (bld.power(h, "guild_hall") if h else 0)


def do_quest(store: Any, g: dict[str, Any], sheet: dict[str, Any], quest_id: str) -> dict[str, Any]:
    from app.play import rations as food

    day = int(clk.read(store)["day"])
    q = next((x for x in quests(g, day) if x["id"] == quest_id), None)
    if not q or q["done"]:
        raise GuildError("That quest is gone or done")
    if q["kind"] == "deliver":
        if q["good"] == "rations":
            if food.rations_in(sheet) < q["n"]:
                raise GuildError(f"You need {q['n']} rations")
            food.take(sheet, q["n"])
        else:
            if bld.held(sheet, q["good"]) < q["n"]:
                raise GuildError(f"You need {q['n']} {q['good']} in your pack")
            bld._use(sheet, q["good"], q["n"])
    elif q["kind"] == "war":
        from app.play import armies

        power = armies.strength(sheet)
        if not power:
            raise GuildError("You have no army: put some of your people on the army job")
        result = armies.battle(random.Random(), power, int(q["foe"]))
        dead = armies.lose_soldiers(sheet, result["loss"])
        if not result["won"]:
            q["done"] = True
            note(g, f"{sheet['name']}'s army was beaten by a rival war band ({dead} lost).", day)
            return {"quest": q, "renown": 0, "lost": dead, "won": False}
        q["lost"] = dead
    else:
        busy = sum(int(m["n"]) for m in g.get("mustered") or [] if int(m["until"]) > day)
        if int(g["manpower"]) - busy < q["n"]:
            raise GuildError(f"The guild needs {q['n']} people free in its pool ({int(g['manpower']) - busy} are)")
        g.setdefault("mustered", []).append({"n": q["n"], "until": day + int(q["days"])})
    q["done"] = True
    gain = round(q["renown"] * _hall_bonus(store, g))
    g["renown"] = int(g["renown"]) + gain
    g["bank"] = int(g["bank"]) + int(q["gold"])
    note(g, f"{sheet['name']}: {q['text']} (+{gain} guild renown, +{q['gold']} gold to the bank)", day)
    return {"quest": q, "renown": gain, "lost": int(q.get("lost", 0)), "won": True}


def buy_buff(g: dict[str, Any], hero_id: str, buff: str) -> int:
    _need(g, hero_id, "officer", "spend guild renown")
    if buff not in CITY_BUFFS:
        raise GuildError("No such favour")
    now = int(g["buffs"].get(buff, 0))
    if now >= BUFF_MAX:
        raise GuildError("That favour is at its highest rank")
    price = BUFF_COST * (now + 1)
    free = int(g["renown"]) - int(g["renown_spent"])
    if free < price:
        raise GuildError(f"That takes {price} guild renown; the guild has {free}")
    g["renown_spent"] = int(g["renown_spent"]) + price
    g["buffs"][buff] = now + 1
    return now + 1


def buff(g: dict[str, Any] | None, name: str) -> float:
    if not g:
        return 0.0
    return int((g.get("buffs") or {}).get(name, 0)) * float(CITY_BUFFS[name]["per_rank"])


def describe_buff(name: str, rank: int) -> str:
    b = CITY_BUFFS[name]
    v = rank * float(b["per_rank"])
    return b["text"].format(p=round(v * 100), n=round(v))


# ---- cities ----------------------------------------------------------------------------------


def city_of(store: Any, g: dict[str, Any]) -> dict[str, Any] | None:
    return bld.all_(store).get(g.get("city") or "")


def charter(store: Any, g: dict[str, Any], sheet: dict[str, Any], holding: dict[str, Any]) -> dict[str, Any]:
    _need(g, sheet["id"], "leader", "charter a city")
    if g.get("city"):
        raise GuildError("The guild already has a city")
    if holding["kind"] != "village" or holding["owner"] != sheet["id"]:
        raise GuildError("Charter one of your own villages")
    holding["kind"] = "city"
    holding["guild_id"] = g["id"]
    holding["city"] = {"tax": 5, "happiness": 60}
    g["city"] = holding["id"]
    town = store.get_entity(holding["settlement_id"])
    if town:
        store.put_entity("settlement", town["name"], {**town["data"], "kind": "city", "guild_id": g["id"]}, town["id"])
    bld._save(store, holding)
    return holding


def set_tax(holding: dict[str, Any], tax: int) -> int:
    if holding.get("kind") != "city":
        raise GuildError("Only a city sets taxes")
    holding["city"]["tax"] = max(0, min(TAX_MAX, int(tax)))
    return holding["city"]["tax"]


def population(store: Any, holding: dict[str, Any]) -> int:
    town = store.get_entity(holding["settlement_id"])
    return int(((town or {}).get("data") or {}).get("population", 10))


def target_happiness(store: Any, holding: dict[str, Any], g: dict[str, Any] | None) -> int:
    c = holding.get("city") or {"tax": 0}
    return max(0, min(100, 70 - 2 * int(c["tax"]) + 2 * bld.power(holding, "house") + round(buff(g, "hearth"))))


def tax_income(store: Any, holding: dict[str, Any], g: dict[str, Any] | None) -> int:
    c = holding.get("city")
    if not c:
        return 0
    return round(population(store, holding) * int(c["tax"]) * TAX_GOLD * (1 + buff(g, "tithe")))


def defence(store: Any, holding: dict[str, Any], sheet: dict[str, Any] | None = None) -> int:
    g = all_(store).get(holding.get("guild_id") or "")
    from app.play import armies

    army = armies.strength(sheet or {}) // 5
    return bld.defence(holding) + bld.WALL_DEFENCE * bld.power(holding, "walls") + round(buff(g, "walls")) + army


def settle_cities(store: Any, sheet: dict[str, Any], day: int, rng: random.Random | None = None) -> list[str]:
    """Each game day for the hero's villages and cities: happiness drifts, population moves,
    raids come. (Taxes are paid through upkeep.) Returns log lines."""
    from app.worldgen.settings import addon_on  # noqa: F401  (the caller checks the add-on)

    rng = rng or random.Random()
    lines: list[str] = []
    fall = bool((store.get_meta("settings") or {}).get("offscreen_fall"))
    for h in bld.mine(store, sheet["id"]):
        if h["kind"] == "plot":
            continue
        last = int(h.get("raid_day", day))
        h["raid_day"] = day
        g = all_(store).get(h.get("guild_id") or "")
        for _ in range(max(0, day - last)):
            if h.get("city"):
                c = h["city"]
                aim = target_happiness(store, h, g)
                c["happiness"] = int(c["happiness"]) + max(-5, min(5, aim - int(c["happiness"])))
                town = store.get_entity(h["settlement_id"])
                if town:
                    pop = int(town["data"].get("population", 10))
                    pop += 5 if c["happiness"] >= 70 else (-5 if c["happiness"] < 35 else 0)
                    store.put_entity("settlement", town["name"], {**town["data"], "population": max(10, pop)}, town["id"])
            if h["buildings"] and rng.random() < RAID_ODDS:
                lines.append(_raid(store, h, sheet, rng, fall))
        bld._save(store, h)
    return lines


def _raid(store: Any, h: dict[str, Any], sheet: dict[str, Any], rng: random.Random, fall: bool) -> str:
    strength = RAID_BASE + len(h["buildings"]) // 2 + rng.randint(0, 6)
    held = defence(store, h, sheet)
    if held >= strength:
        return f"Raiders came at {h['name']} and broke on its defences (defence {held} against {strength})."
    h["store"] = {k: int(v) // 2 for k, v in (h.get("store") or {}).items()}
    if h.get("city"):
        h["city"]["happiness"] = max(0, int(h["city"]["happiness"]) - 10)
    built = [b for b in h["buildings"] if int(b["level"]) >= 1]
    hit = rng.choice(built) if built else None
    out = f"Raiders broke into {h['name']} (defence {held} against {strength}) and carried off half its stores"
    if hit:
        if int(hit["level"]) > 1 or not fall:
            hit["level"] = max(1, int(hit["level"]) - 1) if int(hit["level"]) > 1 else 1
            out += f"; {hit['name']} was damaged"
        else:
            h["buildings"].remove(hit)
            out += f"; {hit['name']} was burned to the ground"
    return out + ". Build watchtowers and walls, or keep an army."


def upkeep_lines(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for h in bld.mine(store, sheet["id"]):
        if h.get("city"):
            g = all_(store).get(h.get("guild_id") or "")
            n = tax_income(store, h, g)
            if n:
                out.append({"label": f"Taxes from {h['name']}", "amount": n})
    return out


def view(store: Any, sheet: dict[str, Any], town: dict[str, Any] | None) -> dict[str, Any]:
    day = int(clk.read(store)["day"])
    g = of_hero(store, sheet["id"])
    invites = [{"id": x["id"], "name": x["name"]} for x in all_(store).values() if sheet["id"] in x.get("invites", [])]
    out: dict[str, Any] = {"guild": None, "invites": invites, "found_cost": FOUND_COST, "town": town["name"] if town else None}
    villages = [{"id": h["id"], "name": h["name"]} for h in bld.mine(store, sheet["id"]) if h["kind"] == "village"]
    if not g:
        return {**out, "villages": villages}
    city = city_of(store, g)
    others = [c for c in store.list_characters() if c["id"] not in g["members"] and c.get("owner") != "ai" and not c.get("dead")]
    busy = sum(int(m["n"]) for m in g.get("mustered") or [] if int(m["until"]) > day)
    out["guild"] = {
        **{k: g[k] for k in ("id", "name", "founded_in", "bank", "vault", "manpower", "log")},
        "manpower_free": int(g["manpower"]) - busy,
        "renown": int(g["renown"]),
        "renown_free": int(g["renown"]) - int(g["renown_spent"]),
        "my_rank": rank_of(g, sheet["id"]),
        "members": [{"id": k, **v} for k, v in g["members"].items()],
        "can_invite": [{"id": c["id"], "name": c["name"]} for c in others if c["id"] not in g["invites"]],
        "quests": quests(g, day),
        "buffs": [
            {"id": k, "label": b["label"], "rank": int(g["buffs"].get(k, 0)), "max": BUFF_MAX,
             "text": describe_buff(k, int(g["buffs"].get(k, 0))) if g["buffs"].get(k) else "",
             "cost": BUFF_COST * (int(g["buffs"].get(k, 0)) + 1)}  # fmt: skip
            for k, b in CITY_BUFFS.items()
        ],
        "city": {
            "id": city["id"],
            "name": city["name"],
            "population": population(store, city),
            "tax": city["city"]["tax"],
            "tax_max": TAX_MAX,
            "happiness": city["city"]["happiness"],
            "aim": target_happiness(store, city, g),
            "income": tax_income(store, city, g),
            "defence": defence(store, city, sheet),
        }
        if city
        else None,
    }
    save(store, g)
    return {**out, "villages": villages}
