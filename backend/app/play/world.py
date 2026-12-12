"""The living world: what happens while the player is busy elsewhere.

The world ticks once per in-game day the player rests (a long rest, or each day of Pass
time). All of it is code: factions gain and lose power, fall out and go to war, towns
boom, sicken, are besieged and change hands, and roads fill with bandits. Each change is
written up as a short news item from a template, added to the codex entry of whoever it
touched (the old text is kept as a revision), and shown to the DM, who weaves it into
the story. No model call is made, so a rest costs no more time than before.

With the world-creation setting ``offscreen_fall`` on, a town can be razed and named
people can die, but never where the player is standing, never a companion, and never
someone whose quest the player is on.
"""

from __future__ import annotations

import random
import zlib
from typing import Any

from app.storage.world_store import WorldStore

# How often something happens, by the world's pace (chance of an event per day).
PACE = {"still": 0.0, "slow": 0.3, "normal": 0.55, "fast": 0.85}
BATTLE_ODDS = 0.5  # per day of war, scaled by pace
PEACE_ODDS = 0.08
WAR_AT = -60  # factions this hostile go to war
MAX_WARS = 2
RIVAL_START = -40
KIND_PROSPERITY = {"hamlet": 1, "outpost": 1, "village": 2, "fortress": 3, "town": 3, "city": 4, "capital": 5}

# Lasting conditions on a town or region: price multiplier, extra road danger, days.
EFFECTS: dict[str, dict[str, Any]] = {
    "festival": {"price": 0.9, "danger": 0, "days": 5, "label": "a festival"},
    "harvest": {"price": 0.9, "danger": 0, "days": 8, "label": "a good harvest"},
    "plague": {"price": 1.2, "danger": 0, "days": 8, "label": "a plague", "thin_stock": True},
    "siege": {"price": 1.3, "danger": 1, "days": 6, "label": "a siege", "thin_stock": True},
    "bandits": {"price": 1.0, "danger": 1, "days": 6, "label": "bandits on the roads"},
    "war": {"price": 1.15, "danger": 1, "days": 0, "label": "war"},
    "raided": {"price": 1.15, "danger": 0, "days": 4, "label": "the wake of a raid", "thin_stock": True},
}
NEWS_KEPT = 40
CODEX_LINES = 4
RAZE_ODDS = 0.35  # a starving, besieged town is razed (when the setting allows)
DEATH_ODDS = 0.3  # someone named dies in a plague or a fall


def settings(store: WorldStore) -> dict[str, Any]:
    s = store.get_meta("settings") or {}
    return {
        "world_pace": s.get("world_pace") or "normal",
        "offscreen_fall": bool(s.get("offscreen_fall", False)),
    }


def _day(store: WorldStore) -> int:
    return int((store.get_meta("clock") or {}).get("day", 1))


def _seeded(key: str, lo: int, hi: int) -> int:
    return lo + zlib.crc32(key.encode()) % (hi - lo + 1)


def _by_name(entities: list[dict[str, Any]], name: str | None) -> dict[str, Any] | None:
    if not name:
        return None
    low = name.strip().lower()
    return next((e for e in entities if e["name"].lower() == low), None)


def state(store: WorldStore) -> dict[str, Any]:
    """The simulation's state, built from the generated world the first time it's needed."""
    w = store.get_meta("world")
    factions = store.list_entities("faction")
    towns = store.list_entities("settlement")
    if w is None:
        w = {"factions": {}, "towns": {}, "regions": {}, "wars": [], "ticked_day": _day(store)}
    for f in factions:  # also picks up factions added later (the world editor)
        if f["id"] in w["factions"]:
            continue
        rivals = set(f["data"].get("rival_ids") or [])
        rivals |= {r["id"] for n in f["data"].get("rivals") or [] if (r := _by_name(factions, n))}
        w["factions"][f["id"]] = {
            "power": _seeded(f["id"], 3, 7),
            "relations": {r: RIVAL_START for r in rivals if r != f["id"]},
        }
    for f_id, f in w["factions"].items():  # rivalry goes both ways
        for r, v in f["relations"].items():
            if r in w["factions"]:
                w["factions"][r]["relations"].setdefault(f_id, v)
    for t in towns:
        if t["id"] in w["towns"]:
            continue
        d = t["data"]
        ruler = d.get("ruling_faction_id") or (_by_name(factions, d.get("ruling_faction")) or {}).get("id")
        w["towns"][t["id"]] = {
            "prosperity": KIND_PROSPERITY.get(d.get("kind", "village"), 2),
            "controller": ruler,
            "status": d.get("status", "standing"),
            "effects": [],
        }
    return w


def _save(store: WorldStore, w: dict[str, Any]) -> None:
    store.set_meta("world", w)


def news(store: WorldStore, limit: int = NEWS_KEPT) -> list[dict[str, Any]]:
    return (store.get_meta("news") or [])[-limit:]


def wars(store: WorldStore) -> list[dict[str, Any]]:
    w = state(store)
    out = []
    for war in w["wars"]:
        a, b = store.get_entity(war["a"]), store.get_entity(war["b"])
        if a and b:
            out.append({**war, "a_name": a["name"], "b_name": b["name"]})
    return out


def town_effects(store: WorldStore, settlement: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The conditions a town is living under today (plague, siege, a festival, war)."""
    if not settlement:
        return []
    w = state(store)
    t = w["towns"].get(settlement["id"])
    if not t:
        return []
    day = _day(store)
    out = [e for e in t["effects"] if e["until"] >= day]
    if t["controller"] and any(t["controller"] in (x["a"], x["b"]) for x in w["wars"]):
        out.append({"kind": "war", "until": day})
    return out


def price_factor(store: WorldStore, settlement: dict[str, Any] | None) -> float:
    f = 1.0
    for e in town_effects(store, settlement):
        f *= EFFECTS[e["kind"]]["price"]
    return round(f, 3)


def thin_stock(store: WorldStore, settlement: dict[str, Any] | None) -> bool:
    return any(EFFECTS[e["kind"]].get("thin_stock") for e in town_effects(store, settlement))


def is_ruined(store: WorldStore, settlement: dict[str, Any] | None) -> bool:
    if not settlement:
        return False
    if settlement["data"].get("status") == "ruined":
        return True
    t = (store.get_meta("world") or {}).get("towns", {}).get(settlement["id"])
    return bool(t and t["status"] == "ruined")


def is_dead(npc: dict[str, Any]) -> bool:
    return npc["data"].get("status") == "dead"


def danger_bonus(store: WorldStore) -> dict[str, int]:
    """Extra road danger per region: +1 for bandits, +1 for a siege or war in one of its towns."""
    w = store.get_meta("world")
    if not w:
        return {}
    day = _day(store)
    bonus: dict[str, int] = {}
    for rid, effects in w.get("regions", {}).items():
        if any(e["until"] >= day for e in effects):
            bonus[rid] = 1
    fighting: set[str] = set()
    for t in store.list_entities("settlement"):
        rid = t["data"].get("region_id")
        if rid and any(EFFECTS[e["kind"]]["danger"] for e in town_effects(store, t)):
            fighting.add(rid)
    for rid in fighting:
        bonus[rid] = bonus.get(rid, 0) + 1
    from app.play import lands

    for rid, fid in lands.controllers(store).items():  # the ruler's patrols
        p = lands.patrols(store.get_entity(fid)) if fid else 0
        if p:
            bonus[rid] = bonus.get(rid, 0) + p
    return {k: v for k, v in bonus.items() if v}


# ---- the tick -------------------------------------------------------------------------


class _Tick:
    def __init__(self, store: WorldStore, rng: random.Random, here: set[str], protected: set[str]):
        self.store = store
        self.rng = rng
        self.w = state(store)
        self.cfg = settings(store)
        self.here = here  # towns a hero stands in: spared the worst
        self.protected = protected
        self.day = _day(store)
        self.items: list[dict[str, Any]] = []
        self.factions = {f["id"]: f for f in store.list_entities("faction")}
        self.towns = {t["id"]: t for t in store.list_entities("settlement")}

    # -- helpers
    def name(self, eid: str | None) -> str:
        e = self.factions.get(eid or "") or self.towns.get(eid or "") or self.store.get_entity(eid or "")
        return e["name"] if e else "someone"

    def report(self, kind: str, text: str, about: list[str]) -> None:
        self.items.append({"day": self.day, "kind": kind, "text": text, "about": [a for a in about if a]})

    def living_towns(self) -> list[str]:
        return [tid for tid, t in self.w["towns"].items() if t["status"] != "ruined" and tid in self.towns]

    def add_effect(self, tid: str, kind: str, by: str | None = None) -> None:
        t = self.w["towns"][tid]
        t["effects"] = [e for e in t["effects"] if e["kind"] != kind and e["until"] >= self.day]
        t["effects"].append({"kind": kind, "until": self.day + EFFECTS[kind]["days"], "by": by})

    def relate(self, a: str, b: str, change: int) -> int:
        fa, fb = self.w["factions"][a], self.w["factions"][b]
        v = max(-100, min(100, fa["relations"].get(b, 0) + change))
        fa["relations"][b] = fb["relations"][a] = v
        return v

    def at_war(self, a: str, b: str | None = None) -> bool:
        return any(
            (a in (x["a"], x["b"])) and (b is None or b in (x["a"], x["b"])) for x in self.w["wars"]
        )

    # -- one day
    def run_day(self) -> None:
        pace = PACE.get(self.cfg["world_pace"], PACE["normal"])
        from app.play import raids

        raids.land_due(self)  # raids nobody met land even in a still world
        if pace <= 0:
            return
        raids.maybe_announce(self, pace)
        for war in list(self.w["wars"]):
            if self.rng.random() < BATTLE_ODDS * (0.5 + pace):
                self.battle(war)
            elif self.rng.random() < PEACE_ODDS:
                self.peace(war)
        if self.rng.random() < pace:
            self.event()

    def event(self) -> None:
        choices = [
            (self.rivalry, 3),
            (self.pact, 1),
            (self.fortune, 2),
            (self.boom, 2),
            (self.plague, 1),
            (self.bandits, 2),
        ]
        fns, weights = zip(*choices)
        self.rng.choices(fns, weights)[0]()

    def pair(self, hostile: bool) -> tuple[str, str] | None:
        ids = list(self.w["factions"])
        if len(ids) < 2:
            return None
        pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1 :] if not self.at_war(a, b)]
        if not pairs:
            return None
        weight = [
            max(1, (-self.w["factions"][a]["relations"].get(b, 0) if hostile else 50 + self.w["factions"][a]["relations"].get(b, 0)))
            for a, b in pairs
        ]
        return self.rng.choices(pairs, weight)[0]

    def rivalry(self) -> None:
        p = self.pair(hostile=True)
        if not p:
            return
        a, b = p
        v = self.relate(a, b, -self.rng.randint(15, 25))
        if v <= WAR_AT and len(self.w["wars"]) < MAX_WARS:
            self.w["wars"].append({"a": a, "b": b, "since": self.day})
            self.report("war", f"War: {self.name(a)} and {self.name(b)} have taken up arms against each other.", [a, b])
        else:
            self.report(
                "rivalry", f"Tension grows between {self.name(a)} and {self.name(b)}: insults, a raid, a broken deal.", [a, b]
            )

    def pact(self) -> None:
        p = self.pair(hostile=False)
        if not p:
            return
        a, b = p
        self.relate(a, b, self.rng.randint(15, 25))
        self.report("pact", f"{self.name(a)} and {self.name(b)} have struck an agreement.", [a, b])

    def fortune(self) -> None:
        a = self.rng.choice(list(self.w["factions"])) if self.w["factions"] else None
        if not a:
            return
        f = self.w["factions"][a]
        up = self.rng.random() < 0.5
        f["power"] = max(1, min(10, f["power"] + (1 if up else -1)))
        self.report(
            "power",
            f"{self.name(a)} grows stronger: new recruits and full coffers."
            if up
            else f"{self.name(a)} is weakened: a leader's misstep, a lost shipment, defections.",
            [a],
        )

    def troubled(self, tid: str) -> bool:
        return any(
            e["kind"] in ("plague", "siege", "festival", "harvest") and e["until"] >= self.day
            for e in self.w["towns"][tid]["effects"]
        )

    def boom(self) -> None:
        towns = [t for t in self.living_towns() if not self.troubled(t)]  # no feasts in a plague town
        if not towns:
            return
        tid = self.rng.choice(towns)
        t = self.w["towns"][tid]
        kind = self.rng.choice(["festival", "harvest"])
        t["prosperity"] = min(5, t["prosperity"] + 1)
        self.add_effect(tid, kind)
        text = (
            f"{self.name(tid)} holds a festival; the markets are full and prices are low."
            if kind == "festival"
            else f"A good harvest around {self.name(tid)}: food is cheap and spirits are high."
        )
        self.report(kind, text, [tid])

    def plague(self) -> None:
        towns = [t for t in self.living_towns() if not self.troubled(t)]
        if not towns:
            return
        tid = self.rng.choice(towns)
        t = self.w["towns"][tid]
        t["prosperity"] = max(1, t["prosperity"] - 1)
        self.add_effect(tid, "plague")
        self.report("plague", f"Sickness spreads in {self.name(tid)}. Shops close early and prices climb.", [tid])
        self.maybe_die(tid, "the sickness")

    def bandits(self) -> None:
        regions = [
            r["id"]
            for r in self.store.list_entities("region")
            if not any(e["until"] >= self.day for e in self.w["regions"].get(r["id"], []))
        ]
        if not regions:
            return
        rid = self.rng.choice(regions)
        effects = [e for e in self.w["regions"].get(rid, []) if e["until"] >= self.day]
        effects.append({"kind": "bandits", "until": self.day + EFFECTS["bandits"]["days"]})
        self.w["regions"][rid] = effects
        self.report("bandits", f"Bandits prey on travellers in {self.name(rid)}. The roads there are more dangerous.", [rid])

    def battle(self, war: dict[str, Any]) -> None:
        a, b = war["a"], war["b"]
        fa, fb = self.w["factions"][a], self.w["factions"][b]
        ra = fa["power"] + self.rng.randint(1, 6)
        rb = fb["power"] + self.rng.randint(1, 6)
        win, lose = (a, b) if ra >= rb else (b, a)
        self.w["factions"][lose]["power"] = max(1, self.w["factions"][lose]["power"] - 1)
        held = [tid for tid in self.living_towns() if self.w["towns"][tid]["controller"] == lose]
        if not held:
            self.report("battle", f"{self.name(win)} beats {self.name(lose)} in the field.", [win, lose])
        else:
            tid = self.rng.choice(held)
            t = self.w["towns"][tid]
            besieged = any(e["kind"] == "siege" and e["until"] >= self.day for e in t["effects"])
            if not besieged:
                self.add_effect(tid, "siege", by=win)
                t["prosperity"] = max(1, t["prosperity"] - 1)
                self.report("siege", f"{self.name(win)} lays siege to {self.name(tid)}, held by {self.name(lose)}.", [tid, win, lose])
            elif (
                self.cfg["offscreen_fall"]
                and t["prosperity"] <= 1
                and tid not in self.here
                and self.rng.random() < RAZE_ODDS
            ):
                self.raze(tid, win)
            else:
                self.capture(tid, win, lose)
        if self.w["factions"][lose]["power"] <= 1:
            self.end_war(war, f"{self.name(lose)} sues for peace. {self.name(win)} has won the war.")

    def capture(self, tid: str, win: str, lose: str) -> None:
        t = self.w["towns"][tid]
        t["controller"] = win
        t["effects"] = [e for e in t["effects"] if e["kind"] != "siege"]
        town = self.towns[tid]
        data = {**town["data"], "ruling_faction": self.name(win), "ruling_faction_id": win}
        self.store.put_entity("settlement", town["name"], data, entity_id=tid)
        self.towns[tid] = {**town, "data": data}
        self.report(
            "capture", f"{self.name(tid)} falls to {self.name(win)}. The banners of {self.name(lose)} come down.", [tid, win, lose]
        )

    def raze(self, tid: str, by: str) -> None:
        t = self.w["towns"][tid]
        t["status"] = "ruined"
        t["effects"] = []
        town = self.towns[tid]
        data = {**town["data"], "status": "ruined"}
        self.store.put_entity("settlement", town["name"], data, entity_id=tid)
        self.towns[tid] = {**town, "data": data}
        self.report("razed", f"{self.name(tid)} is burned by {self.name(by)}. Survivors scatter to the roads.", [tid, by])
        for npc in self.store.list_entities("npc"):
            if npc["data"].get("settlement_id") == tid and npc["id"] not in self.protected and not is_dead(npc):
                self.kill(npc, f"in the fall of {self.name(tid)}")

    def maybe_die(self, tid: str, cause: str) -> None:
        if not self.cfg["offscreen_fall"] or tid in self.here or self.rng.random() >= DEATH_ODDS:
            return
        people = [
            n
            for n in self.store.list_entities("npc")
            if n["data"].get("settlement_id") == tid and n["id"] not in self.protected and not is_dead(n)
        ]
        if people:
            self.kill(self.rng.choice(people), f"of {cause}")

    def kill(self, npc: dict[str, Any], how: str) -> None:
        data = {**npc["data"], "status": "dead", "died_day": self.day}
        self.store.put_entity("npc", npc["name"], data, entity_id=npc["id"])
        self.report("death", f"{npc['name']} has died {how}.", [npc["id"], npc["data"].get("settlement_id")])

    def peace(self, war: dict[str, Any]) -> None:
        self.end_war(war, f"{self.name(war['a'])} and {self.name(war['b'])} agree a truce.")

    def end_war(self, war: dict[str, Any], text: str) -> None:
        if war in self.w["wars"]:
            self.w["wars"].remove(war)
        self.relate(war["a"], war["b"], 30)
        self.report("peace", text, [war["a"], war["b"]])


def tick(
    store: WorldStore,
    rng: random.Random | None = None,
    days: int = 1,
    here_id: str | None = None,
    protected: set[str] | None = None,
    here_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Advance the world by some days (the clock itself is moved by the caller). Returns the news."""
    rng = rng or random.Random()
    here = set(here_ids or ()) | ({here_id} if here_id else set())
    t = _Tick(store, rng, here, protected or set())
    start = t.day - days + 1
    for d in range(days):
        t.day = start + d
        t.run_day()
    t.w["ticked_day"] = _day(store)
    _save(store, t.w)
    if t.items:
        store.set_meta("news", (store.get_meta("news") or [])[-NEWS_KEPT:] + t.items)
        _to_codex(store, t.items)
        store.log_event("world_tick", {"days": days, "news": len(t.items)})
        from app.play import chronicle as chron

        chron.news(store, t.items)
    return t.items


def _to_codex(store: WorldStore, items: list[dict[str, Any]]) -> None:
    """Add each item to the codex entries it touches, under 'Recent events'."""
    by_entity: dict[str, list[str]] = {}
    for it in items:
        for eid in it["about"]:
            by_entity.setdefault(eid, []).append(f"Day {it['day']}: {it['text']}")
    if not by_entity:
        return
    for entry in store.list_lore(include_undiscovered=True):
        lines = by_entity.get(entry.get("entity_id") or "")
        if not lines:
            continue
        body = entry["body"]
        head, sep, tail = body.partition("\n\n## Recent events\n")
        old = [ln[2:] for ln in tail.splitlines() if ln.startswith("- ")] if sep else []
        recent = (old + lines)[-CODEX_LINES:]
        store.update_lore(entry["id"], body=head.rstrip() + "\n\n## Recent events\n" + "\n".join(f"- {ln}" for ln in recent))


def brief(store: WorldStore, settlement: dict[str, Any] | None) -> str:
    """For the DM: the latest news, and what the current town is living through."""
    lines = []
    if settlement:
        if is_ruined(store, settlement):
            lines.append(f"{settlement['name']} lies in ruins: burned, mostly empty, scavengers and survivors only.")
        else:
            labels = [EFFECTS[e["kind"]]["label"] for e in town_effects(store, settlement)]
            if labels:
                lines.append(f"{settlement['name']} is living through {', '.join(labels)}.")
    if settlement:
        from app.play import raids

        raid = raids.at(store, settlement["id"])
        if raid:
            who = (store.get_entity(raid["by"]) or {}).get("name") if raid.get("by") else "Raiders"
            lines.append(f"{who} are expected to raid {settlement['name']} on day {raid['due']}; people here are afraid.")
    recent = news(store, 3)
    if recent:
        lines.append("Recent news people talk about: " + " ".join(n["text"] for n in recent))
    return "WORLD NEWS:\n" + "\n".join(lines) if lines else ""


def overview(store: WorldStore) -> dict[str, Any]:
    """For the News view: the board, wars, and how each town is doing."""
    from app.play import raids as raids_

    here = (store.get_meta("party") or {}).get("hex")
    w = state(store)
    day = _day(store)
    towns = []
    for t in store.list_entities("settlement"):
        s = w["towns"].get(t["id"])
        if not s:
            continue
        towns.append(
            {
                "id": t["id"],
                "name": t["name"],
                "prosperity": s["prosperity"],
                "status": s["status"],
                "ruler": store.get_entity(s["controller"])["name"] if s["controller"] and store.get_entity(s["controller"]) else None,
                "effects": [
                    {"kind": e["kind"], "label": EFFECTS[e["kind"]]["label"], "until": e["until"]}
                    for e in town_effects(store, t)
                ],
            }
        )
    factions = [
        {"id": fid, "name": f["name"], "power": w["factions"][fid]["power"]}
        for fid, f in ((f["id"], f) for f in store.list_entities("faction"))
        if fid in w["factions"]
    ]
    return {
        "day": day,
        "settings": settings(store),
        "news": list(reversed(news(store, 20))),
        "wars": wars(store),
        "factions": sorted(factions, key=lambda f: -f["power"]),
        "towns": towns,
        "raids": [{**r, "here": r["hex"] == here} for r in raids_.markers(store)],
    }
