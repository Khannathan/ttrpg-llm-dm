"""Manpower: the people who work and fight for a hero, as one number.

With the "Manpower and armies" add-on, a hero grows their manpower by:

* recruiting in towns for gold (``RECRUIT_COST`` each; a town only has so many willing
  hands a day, ``TOWN_DAILY`` by size);
* freeing captives: foes who surrendered in a fight, if the hero lets them go free, may
  join (``play["captives"]``);
* convincing a named NPC who likes them (Persuasion): they join as a *leader*, keep their
  name and command a share of the people;
* hiring mercenaries (``MERC_COST``; dearer by the day, but they never desert).

The hero assigns people to jobs (``JOBS``). Gathering and hunting parties work the land
where they were posted and fill a store the hero collects from; building, staffing and the
army are used by later stages (buildings, guilds and cities, armies). The hero can command
``COMMAND_BASE`` people on jobs, plus ``COMMAND_PER_LEADER`` for each leader (named NPCs who
joined, and companions).

People cost wages and food every game day, which show in upkeep. While the hero owes
upkeep, morale falls; below ``DESERT_AT`` people leave (mercenaries excepted).
"""

from __future__ import annotations

import random
from typing import Any

RECRUIT_COST = 20
MERC_COST = 40
WAGE = 1  # gold a person, a day
MERC_WAGE = 3
FOOD = 0.5  # gold of food a person, a day
TOWN_DAILY = {"village": 4, "town": 10, "city": 25}
JOBS = {
    "army": "Army",
    "building": "Building",
    "gathering": "Gathering",
    "hunting": "Hunting",
    "staffing": "Staffing",
    "crew": "Ship's crew",
}
COMMAND_BASE = 20
COMMAND_PER_LEADER = 30
MORALE_START = 70
MORALE_PAID = 5
MORALE_UNPAID = 15
DESERT_AT = 25
DESERT_SHARE = 0.1
GATHER_RATE = 0.5  # materials a gatherer brings in a day
HUNT_RATE = 0.4  # beast materials a hunter brings in a day
HUNT_FOOD = 0.5  # rations a hunter brings in a day
STORE_CAP = 300
CONVINCE_AT = 15  # affinity an NPC needs before they'll hear you out
CONVINCE_DC = 15
CAPTIVE_ODDS = 0.6  # each freed captive who chooses to stay
GATHER_SKILLS = ("mining", "woodcutting", "herbalism", "fishing")


class ManpowerError(ValueError):
    pass


def of(sheet: dict[str, Any]) -> dict[str, Any]:
    m = sheet.setdefault("manpower", {})
    m.setdefault("people", 0)  # recruits, freed captives (mercenaries counted apart)
    m.setdefault("mercs", 0)
    m.setdefault("jobs", {k: 0 for k in JOBS})
    m.setdefault("morale", MORALE_START)
    m.setdefault("leaders", [])
    m.setdefault("stores", {})
    m.setdefault("recruited", {})
    return m


def total(sheet: dict[str, Any]) -> int:
    m = sheet.get("manpower") or {}
    return int(m.get("people", 0)) + int(m.get("mercs", 0)) + len(m.get("leaders") or [])


def assigned(m: dict[str, Any]) -> int:
    return sum(int(v) for v in (m.get("jobs") or {}).values())


def idle(sheet: dict[str, Any]) -> int:
    m = of(sheet)
    return int(m["people"]) + int(m["mercs"]) - assigned(m)


def command(sheet: dict[str, Any], companions: int = 0) -> int:
    return COMMAND_BASE + COMMAND_PER_LEADER * (len(of(sheet)["leaders"]) + companions)


def daily_cost(sheet: dict[str, Any]) -> dict[str, int]:
    m = sheet.get("manpower") or {}
    people = int(m.get("people", 0)) + len(m.get("leaders") or [])
    mercs = int(m.get("mercs", 0))
    return {
        "wages": people * WAGE,
        "mercs": mercs * MERC_WAGE,
        "food": round((people + mercs) * FOOD),
    }


def upkeep_lines(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    c = daily_cost(sheet)
    return [
        {"label": "Wages for your people", "amount": -c["wages"]},
        {"label": "Mercenaries' pay", "amount": -c["mercs"]},
        {"label": "Food for your people", "amount": -c["food"]},
    ]


def room_today(sheet: dict[str, Any], town: dict[str, Any], day: int) -> int:
    m = of(sheet)
    seen = m["recruited"].get(town["id"]) or {}
    used = int(seen.get("n", 0)) if seen.get("day") == day else 0
    return max(0, TOWN_DAILY.get(town["data"].get("kind", "village"), 4) - used)


def recruit(sheet: dict[str, Any], town: dict[str, Any], day: int, n: int, mercs: bool = False) -> int:
    """Take on ``n`` people (or mercenaries) in this town. Returns how many came."""
    m = of(sheet)
    n = max(1, int(n))
    if not mercs:
        n = min(n, room_today(sheet, town, day))
        if n <= 0:
            raise ManpowerError(f"No one else in {town['name']} wants work today")
    price = n * (MERC_COST if mercs else RECRUIT_COST)
    if int(sheet.get("gold", 0)) < price:
        raise ManpowerError(f"That costs {price} gold")
    sheet["gold"] = int(sheet["gold"]) - price
    if mercs:
        m["mercs"] = int(m["mercs"]) + n
    else:
        m["people"] = int(m["people"]) + n
        seen = m["recruited"].get(town["id"]) or {}
        used = int(seen.get("n", 0)) if seen.get("day") == day else 0
        m["recruited"][town["id"]] = {"day": day, "n": used + n}
    return n


def free_captives(sheet: dict[str, Any], count: int, rng: random.Random) -> int:
    """Let captives go; some choose to stay and work for you. Returns how many stayed."""
    stayed = sum(1 for _ in range(max(0, count)) if rng.random() < CAPTIVE_ODDS)
    m = of(sheet)
    m["people"] = int(m["people"]) + stayed
    return stayed


def add_leader(sheet: dict[str, Any], npc: dict[str, Any]) -> dict[str, Any]:
    m = of(sheet)
    if any(x["id"] == npc["id"] for x in m["leaders"]):
        raise ManpowerError(f"{npc['name']} already leads for you")
    leader = {"id": npc["id"], "name": npc["name"], "role": (npc.get("data") or {}).get("role", "")}
    m["leaders"].append(leader)
    return leader


def dismiss(sheet: dict[str, Any], n: int, mercs: bool = False) -> int:
    m = of(sheet)
    key = "mercs" if mercs else "people"
    free = idle(sheet)
    n = max(0, min(int(n), int(m[key]), free))
    if n <= 0:
        raise ManpowerError("Take people off their jobs first")
    m[key] = int(m[key]) - n
    return n


def assign(sheet: dict[str, Any], job: str, n: int, hex_: Any, companions: int = 0) -> int:
    """Set how many people work at ``job`` (posted where the hero stands)."""
    if job not in JOBS:
        raise ManpowerError("No such job")
    m = of(sheet)
    n = max(0, int(n))
    others = assigned(m) - int(m["jobs"].get(job, 0))
    if n + others > int(m["people"]) + int(m["mercs"]):
        raise ManpowerError(f"You have {int(m['people']) + int(m['mercs']) - others} people free for that")
    if n + others > command(sheet, companions):
        raise ManpowerError(f"You can command {command(sheet, companions)} people on jobs; win over leaders for more")
    m["jobs"][job] = n
    if job in ("gathering", "hunting") and n:
        m.setdefault("posts", {})[job] = list(hex_) if hex_ else None
    return n


def _desert(m: dict[str, Any]) -> int:
    """Unpaid people leave: from the idle first, then from jobs."""
    gone = max(1, round(int(m["people"]) * DESERT_SHARE)) if int(m["people"]) else 0
    m["people"] = int(m["people"]) - gone
    over = assigned(m) - int(m["people"]) - int(m["mercs"])
    for job in ("staffing", "building", "gathering", "hunting", "crew", "army"):
        if over <= 0:
            break
        cut = min(over, int(m["jobs"].get(job, 0)))
        m["jobs"][job] = int(m["jobs"][job]) - cut
        over -= cut
    return gone


def settle(store: Any, sheet: dict[str, Any], day: int) -> list[str]:
    """Each game day since the last: morale moves with pay, parties bring in goods. Call
    after upkeep was collected. Returns lines worth telling the player."""
    m = sheet.get("manpower")
    if not m:
        return []
    last = m.get("day")
    m["day"] = day
    if last is None or day <= int(last):
        return []
    days = day - int(last)
    lines: list[str] = []
    owed = int(sheet.get("upkeep_owed", 0)) > 0
    gone = 0
    for _ in range(days):
        if owed:
            m["morale"] = max(0, int(m["morale"]) - MORALE_UNPAID)
            if int(m["morale"]) < DESERT_AT:
                gone += _desert(m)
        else:
            m["morale"] = min(100, int(m["morale"]) + MORALE_PAID)
    if owed:
        lines.append(f"Your people go unpaid: morale {m['morale']}." + (f" {gone} of them leave." if gone else ""))
    found = _produce(store, m, days)
    if found:
        lines.append("Your work parties bring in " + ", ".join(f"{v} {k}" for k, v in found.items()) + ".")
    return lines


def _produce(store: Any, m: dict[str, Any], days: int) -> dict[str, int]:
    from app.skills import catalog as cat

    jobs = m.get("jobs") or {}
    posts = m.get("posts") or {}
    stores = m.setdefault("stores", {})
    held = sum(int(s["qty"]) for s in stores.values())
    found: dict[str, int] = {}
    work = []
    g = int(jobs.get("gathering", 0))
    h = int(jobs.get("hunting", 0))
    for d in range(days):
        if g:
            sk = GATHER_SKILLS[(int(m.get("day", 0)) + d) % len(GATHER_SKILLS)]
            work.append((sk, g * GATHER_RATE, posts.get("gathering")))
        if h:
            work.append(("hunting", h * HUNT_RATE, posts.get("hunting")))
            work.append(("rations", h * HUNT_FOOD, None))
    carry = m.setdefault("carry", {})
    for sk, amount, hex_ in work:
        whole = int(amount + float(carry.get(sk, 0)))
        carry[sk] = round(amount + float(carry.get(sk, 0)) - whole, 3)
        whole = min(whole, STORE_CAP - held)
        if whole <= 0:
            continue
        if sk == "rations":
            name = "Rations"
        else:
            name = cat.product(store, cat.skill(store, sk), 0, hex_)
        key = f"{sk}:{name}"
        entry = stores.setdefault(key, {"skill": sk, "name": name, "qty": 0})
        entry["qty"] = int(entry["qty"]) + whole
        held += whole
        found[name] = found.get(name, 0) + whole
    return found


def collect(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Move everything in the stores into the hero's pack."""
    from app.rules import items as itm
    from app.skills import catalog as cat
    from app.skills import training as trn

    m = of(sheet)
    got = []
    for key, s in list(m["stores"].items()):
        if s["skill"] == "rations":
            item = itm.make_item("rations", source="your hunters", qty=int(s["qty"]))
        else:
            item = trn.material_item(store, cat.skill(store, s["skill"]), 0, qty=int(s["qty"]), name=s["name"])
        got.append(itm.add_item(sheet, item))
        del m["stores"][key]
    return got


def view(sheet: dict[str, Any], companions: list[dict[str, Any]], town: dict[str, Any] | None, day: int) -> dict[str, Any]:
    m = of(sheet)
    return {
        "people": int(m["people"]),
        "mercs": int(m["mercs"]),
        "total": total(sheet),
        "idle": idle(sheet),
        "jobs": [{"id": k, "label": v, "n": int(m["jobs"].get(k, 0))} for k, v in JOBS.items()],
        "morale": int(m["morale"]),
        "leaders": m["leaders"] + [{"id": c["id"], "name": c["name"], "role": "companion"} for c in companions],
        "command": command(sheet, len(companions)),
        "stores": list(m["stores"].values()),
        "costs": daily_cost(sheet),
        "recruit_cost": RECRUIT_COST,
        "merc_cost": MERC_COST,
        "room_today": room_today(sheet, town, day) if town else 0,
        "town": town["name"] if town else None,
    }
