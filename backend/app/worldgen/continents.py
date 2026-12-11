"""The world keeps growing: more continents, built in the background after play begins.

World creation makes the starting continent at the size the player picked and stops, so
play can start. If the world was made with more than one continent, this module builds
the others one model call at a time, in gaps when the model is free (``ContinentWorker``),
or straight through on the world model's own machine with "Two machines" on.

Each new continent is made at the same scale as the first (app/worldgen/scale.py): its own
name and summary, regions, the full count of factions, settlements, places and small sites,
and its own pools of plants, animals and foes, laid out on a map block of the same size. The
blocks sit side by side with open sea between them, so the world's map grows to the right
and downwards and every hex already on it keeps its coordinates. A finished continent's
hexes start in fog like the rest of the unexplored world; the player hears of it as a
rumour in the codex. Sea-going ships (app/play/ships.py) cross the open sea between them.

Everything a step makes is cached as ``gen:c<k>:<step>`` before it's used, so a restart
picks up where it stopped.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from typing import Any

from pydantic import BaseModel, Field

from app.llm.structured import job as llm_job
from app.llm.structured import two_machines
from app.storage.world_store import WorldStore
from app.worldgen import batches, layout, prompts, scale, sites, territory
from app.worldgen import schemas as sc
from app.worldgen.hexmap import MAP_SIZES, MapFeature, MapRegion, generate_map
from app.worldgen.pipeline import PENDING, POOLS, NameMatcher, _brief_from_codex, ordered
from app.worldgen.settings import WorldSettings

log = logging.getLogger(__name__)

SEA_GAP = 8  # columns (and rows, rounded to even) of open sea between two continents
GRID_COLS = 3  # continents per row of the world map: 1-3 in one row, 4-6 in two
QUIET_S = 20.0  # with one machine, wait this long after the last model call
TICK_S = float(os.environ.get("TTRPG_CONTINENT_TICK", os.environ.get("TTRPG_CLOCK_TICK", "5")))
STEPS = ("land", "regions", "factions", "settlements", "points", "sites", "plants", "animals", "foes")


class ContinentOverview(BaseModel):
    name: sc.Short = Field(description="The continent's name")
    summary: sc.Para = Field(description="2-4 sentences: what this land is like and what sets it apart")
    how_known: sc.Short = Field(
        description="What the people of the first continent say about it, one sentence: a sailors' tale or rumour"
    )


def offset(index: int, cols: int, rows: int) -> tuple[int, int]:
    """Where continent ``index`` (0 = the starting one) sits on the world map. Rows stay
    even so the hex grid's odd-row shift lines up."""
    gap_rows = SEA_GAP + (SEA_GAP % 2)
    stride_r = rows + gap_rows
    stride_r += stride_r % 2
    return (index % GRID_COLS) * (cols + SEA_GAP), (index // GRID_COLS) * stride_r


def plan(store: WorldStore) -> list[dict[str, Any]]:
    """Every continent of the world and how far along it is. The first is the starting one."""
    return store.get_world_meta("continents") or []


def start(store: WorldStore, settings: WorldSettings) -> None:
    """Called when world creation finishes: note the continents still to build."""
    if settings.continents <= 1 or plan(store):
        return
    ov = store.get_meta("overview") or {}
    rows = [{"index": 0, "name": ov.get("name", ""), "status": "ready"}]
    rows += [{"index": i, "name": "", "status": "waiting"} for i in range(1, settings.continents)]
    store.set_world_meta("continents", rows)


def pending(store: WorldStore) -> dict[str, Any] | None:
    return next((c for c in plan(store) if c["status"] != "ready"), None)


def _set(store: WorldStore, index: int, **changes: Any) -> None:
    rows = plan(store)
    for c in rows:
        if c["index"] == index:
            c.update(changes)
    store.set_world_meta("continents", rows)


def _context(store: WorldStore, index: int) -> str:
    land = store.get_meta(f"gen:c{index}:land") or {}
    parts = [_brief_from_codex(store)]
    others = [c["name"] for c in plan(store) if c["status"] == "ready" and c["name"]]
    if others:
        parts.append("KNOWN CONTINENTS: " + ", ".join(others))
    if land:
        parts.append(f"THIS NEW CONTINENT: {land['name']} - {land['summary']}")
    for key, label, fmt in (
        ("regions", "ITS REGIONS", lambda r: f"{r['name']} ({r['biome']}, {r['location']}, danger {r['danger_level']})"),
        ("factions", "ITS FACTIONS", lambda f: f"{f['name']} ({f['kind']}, based in {f['home_region']})"),
        ("settlements", "ITS SETTLEMENTS", lambda t: f"{t['name']} ({t['kind']} in {t['region']})"),
    ):
        data = store.get_meta(f"gen:c{index}:{key}")
        if data:
            parts.append(label + ":\n" + "\n".join(f"- {fmt(x)}" for x in data[key]))
    races = [e["name"] for e in store.list_entities("race")]
    parts.append("PEOPLES OF THE WORLD: " + ", ".join(races))
    return "\n\n".join(parts)


def _task(step: str, settings: WorldSettings) -> tuple[type[BaseModel], Any]:
    """The step's schema and its task: text for the land, and for the lists a function of
    how many to make in this batch."""
    if step == "land":
        return ContinentOverview, (
            "Across the sea from the known lands lies another continent nobody from there has mapped. "
            "Invent it: its name, what it is like, and the tale sailors tell of it. Make it feel different "
            "from the lands already established, while fitting the same world."
        )
    if step == "regions":
        return sc.RegionList, lambda n: prompts.regions_task(settings, n) + " These regions are all on the new continent."
    if step == "factions":
        return sc.FactionList, lambda n: (
            f"Create exactly {n} factions native to the new continent, each with a home region "
            "from its regions above, a named leader, and rivals among these or the known factions."
        )
    if step == "settlements":
        return sc.SettlementList, lambda n: prompts.settlements_task(settings, n) + (
            " All on the new continent's regions, with peoples from the list above."
        )
    if step == "points":
        return sc.PointList, lambda n: prompts.points_task(settings, n) + " All on the new continent's regions."
    return POOLS.get(step, sc.SiteNames), None  # sites; plants, animals, foes: the task depends on what's made (build_step)


LINES = {
    "regions": lambda r: f"{r['name']} ({r.get('biome', '')}, {r.get('location', '')}, danger {r.get('danger_level', '')})",
    "factions": lambda f: f"{f['name']} ({f.get('kind', '')}, based in {f.get('home_region', '')})",
    "settlements": lambda t: f"{t['name']} ({t.get('kind', '')} in {t.get('region', '')})",
    "points": lambda p: f"{p['name']} ({p.get('kind', '')} in {p.get('region', '')})",
    "plants": lambda x: x["name"],
    "animals": lambda x: x["name"],
    "foes": lambda x: x["name"],
}


def spot_seed(store: WorldStore, k: int) -> str:
    """The seed that spreads continent ``k``'s regions (app/worldgen/layout.py)."""
    return f"{store.get_world_meta('seed') or 0}:c{k}"


def site_plan(store: WorldStore, settings: WorldSettings, k: int) -> list[dict[str, Any]]:
    """Continent ``k``'s small sites (sites.py)."""
    regions = (store.get_meta(f"gen:c{k}:regions") or {}).get("regions") or []
    return sites.plan(regions, counts(settings)["sites"], spot_seed(store, k))


def rulers(store: WorldStore, k: int) -> dict[str, str | None]:
    """Who holds each of continent ``k``'s regions at the start (territory.py)."""
    regions = layout.place_regions(store.get_meta(f"gen:c{k}:regions")["regions"], spot_seed(store, k))
    return territory.by_name(regions, store.get_meta(f"gen:c{k}:factions")["factions"], spot_seed(store, k))


def world_names(store: WorldStore) -> list[str]:
    """Every name the world already has, so a new continent's things never repeat one."""
    return [e["name"] for e in store.list_entities()] + [c.get("name", "") for c in plan(store) if c.get("name")]


def counts(settings: WorldSettings) -> dict[str, int]:
    """Each new continent is made at the same scale as the first (app/worldgen/scale.py)."""
    return settings.counts


async def build_step(llm: Any, store: WorldStore, settings: WorldSettings) -> bool:
    """Do the next piece of work on the next unfinished continent: one model call, or the
    code that lays a finished continent onto the map. False when there's nothing to do."""
    c = pending(store)
    if c is None:
        return False
    k = c["index"]
    if c["status"] == "waiting":
        _set(store, k, status="building", started_at=time.time())
    n = counts(settings)
    for step in STEPS:
        if store.get_meta(f"gen:c{k}:{step}") is not None:
            continue
        schema, task = _task(step, settings)

        async def ask(text: str, schema: type[BaseModel] = schema) -> dict[str, Any]:
            messages = [
                {"role": "system", "content": prompts.system_prompt(settings)},
                {"role": "user", "content": f"ESTABLISHED SO FAR:\n{_context(store, k)}\n\nTASK:\n{text}"},
            ]
            with llm_job("worldgen"):
                return (await llm.generate_json("worldgen", schema, messages)).model_dump(mode="json")

        if step == "land":
            data = await ask(task)
            store.set_meta(f"gen:c{k}:land", data)
            _set(store, k, name=data["name"])
            return True
        # One batch per piece of work, so play always gets the model next.
        if step == "sites":
            plan_ = site_plan(store, settings, k)
            if not plan_:
                store.set_meta(f"gen:c{k}:sites", {"sites": []})
                return True
            await batches.in_order(
                store, f"c{k}:sites", "sites", plan_, scale.PER_CALL["sites"],
                lambda chunk: ask(sites.names_task(chunk), sc.SiteNames), budget=1,
            )  # fmt: skip
            return True

        def text(m: int, made: list[dict[str, Any]], task: Any = task, line: Any = LINES[step], step: str = step) -> str:
            extra = ""
            regions_in = (store.get_meta(f"gen:c{k}:regions") or {}).get("regions") or []
            if step in POOLS:
                from app.worldgen import nature

                return prompts.more(prompts.pool_task(step, m, *nature.focus(regions_in, made)) + " All for the new continent.",
                                    [line(x) for x in made])  # fmt: skip
            if step == "regions":
                extra = layout.places_task(layout.spots(len(made) + m, spot_seed(store, k))[len(made) :])
            elif step == "settlements":
                extra = sites.where_task(sites.town_slots(regions_in, n["settlements"])[len(made) : len(made) + m], rulers(store, k))
            elif step == "points":
                extra = sites.where_task(sites.place_slots(regions_in, n["points"])[len(made) : len(made) + m])
            return prompts.more(task(m) + extra, [line(x) for x in made])

        await batches.make_list(store, f"c{k}:{step}", step, n[step], text, ask, kind=step, taken=world_names(store), budget=1)
        return True
    lay_out(store, settings, k)
    await name_new_spots(llm, store, settings)
    await name_new_bosses(llm, store, settings)
    _set(store, k, status="ready", finished_at=time.time())
    land = store.get_meta(f"gen:c{k}:land") or {}
    store.add_lore(
        land.get("name", "A new land"),
        "rumor",
        f"*{land.get('how_known', '')}*\n\n{land.get('summary', '')}\n\nIt lies across the open sea. "
        "No road reaches it: only a ship could.",
        tags=["continent"],
    )
    store.log_event("continent_ready", {"index": k, "name": land.get("name", "")})
    return True


def lay_out(store: WorldStore, settings: WorldSettings, k: int) -> None:
    """Turn continent ``k``'s drafts into the world's things and paste its map block in."""
    rng = random.Random(f"{store.get_world_meta('seed') or 0}:continent:{k}")
    land = store.get_meta(f"gen:c{k}:land")
    regions_in = store.get_meta(f"gen:c{k}:regions")["regions"]
    factions_in = store.get_meta(f"gen:c{k}:factions")["factions"]
    towns_in = store.get_meta(f"gen:c{k}:settlements")["settlements"]
    points_in = store.get_meta(f"gen:c{k}:points")["points"]
    known = {kind: {e["name"]: e["id"] for e in store.list_entities(kind)} for kind in ("region", "faction", "settlement", "poi", "npc", "race")}
    made: dict[str, dict[str, str]] = {kind: {} for kind in ("region", "faction", "settlement", "poi")}
    tag = {"continent": k, "continent_name": land["name"]}

    def put(kind: str, data: dict[str, Any]) -> str | None:
        name = data["name"].strip()
        taken = {NameMatcher._norm(x) for x in list(known[kind]) + list(made[kind])}
        if NameMatcher._norm(name) in taken:
            return None
        entity_id = store.put_entity(kind, name, {**data, **tag})
        made[kind][name] = entity_id
        return entity_id

    from app.worldgen import nature

    placed = layout.place_regions(regions_in, spot_seed(store, k))
    pools = {kind: (store.get_meta(f"gen:c{k}:{kind}") or {}).get(kind) or [] for kind in POOLS}
    life = nature.settle_pools(store, placed, pools, spot_seed(store, k), merge=True)
    for r in placed:
        put("region", nature.with_beasts(dict(r), life))
    region_ids = list(made["region"].values())
    if not region_ids:
        raise RuntimeError(f"Continent {land['name']} has no regions")
    regions = NameMatcher(made["region"])
    for f in factions_in:
        f = dict(f)
        f["home_region_id"] = regions.match(f["home_region"]) or rng.choice(region_ids)
        put("faction", f)
    factions = NameMatcher({**known["faction"], **made["faction"]})
    for name, fid in made["faction"].items():
        data = store.get_entity(fid)["data"]
        data["rival_ids"] = sorted({r for r in (factions.match(x) for x in data.get("rivals", [])) if r and r != fid})
        store.put_entity("faction", name, data, fid)
    holder = {made["region"].get(r.strip()): made["faction"].get(f.strip()) if f else None for r, f in rulers(store, k).items()}
    for rid, fid in holder.items():
        if rid and fid:
            ent = store.get_entity(rid)
            store.put_entity("region", ent["name"], {**ent["data"], "claimed_by": fid}, rid)
    races = NameMatcher(known["race"])
    race_ids = list(known["race"].values())
    for t in towns_in:
        t = dict(t)
        t["region_id"] = regions.match(t["region"]) or rng.choice(region_ids)
        t["ruling_faction_id"] = holder.get(t["region_id"])
        t["race_ids"] = sorted({r for r in (races.match(x) for x in t["main_races"]) if r}) or [rng.choice(race_ids)]
        t[PENDING] = True  # its people are written on the first visit
        put("settlement", t)
    for p in points_in:
        p = dict(p)
        p["region_id"] = regions.match(p["region"]) or rng.choice(region_ids)
        put("poi", p)
    names = (store.get_meta(f"gen:c{k}:sites") or {}).get("sites") or []
    for site in sites.entities(site_plan(store, settings, k), names, world_names(store)):
        site["region_id"] = regions.match(site["region"]) or rng.choice(region_ids)
        put("poi", site)
    if not made["settlement"]:
        raise RuntimeError(f"Continent {land['name']} has no settlements")
    # Faction leaders as people to meet, fleshed out by the DM on first meeting.
    town_ids = list(made["settlement"].values())
    for name, fid in made["faction"].items():
        data = store.get_entity(fid)["data"]
        local = [t for t in town_ids if store.get_entity(t)["data"]["region_id"] == data["home_region_id"]]
        leader = store.put_entity(
            "npc",
            data["leader_name"],
            {
                "name": data["leader_name"], "race": "", "race_id": rng.choice(race_ids),
                "occupation": data["leader_title"] or "leader", "settlement": "",
                "settlement_id": rng.choice(local or town_ids), "faction": name, "faction_id": fid,
                "alignment": data["alignment"], "personality": "", "appearance": "",
                "wants": data["goals"][0] if data["goals"] else "", "secret": "", "stub": True, **tag,
            },
        )  # fmt: skip
        store.put_entity("faction", name, {**data, "leader_id": leader}, fid)

    paste_map(store, settings, k, made)
    nature.codex(store, [n.strip().lower() for n in made["region"]])

    from app.worldgen.codex import render

    for kind in ("region", "faction", "settlement", "poi"):
        for entity_id in made[kind].values():
            e = store.get_entity(entity_id)
            out = render(store, e)
            if out:
                title, category, body = out
                store.add_lore(title, category, body, entity_id=entity_id, discovered=False)


def paste_map(store: WorldStore, settings: WorldSettings, k: int, made: dict[str, dict[str, str]]) -> None:
    """Draw continent ``k`` on its own block and add it to the world map, growing the
    world's size with open sea; nothing already on the map moves."""
    cols, rows = MAP_SIZES.get(settings.world_size, MAP_SIZES["medium"])
    ox, oy = offset(k, cols, rows)
    seed = (store.get_world_meta("seed") or 0) * 31 + k
    regions = [
        MapRegion(id=rid, biome=store.get_entity(rid)["data"]["biome"], location=store.get_entity(rid)["data"]["location"],
                  spot=store.get_entity(rid)["data"].get("spot"))
        for rid in made["region"].values()
    ]
    features = [
        MapFeature(id=fid, region_id=store.get_entity(fid)["data"]["region_id"], kind=store.get_entity(fid)["data"]["kind"], is_settlement=kind == "settlement")
        for kind in ("settlement", "poi")
        for fid in made[kind].values()
    ]
    block = generate_map(regions, features, size=settings.world_size, seed=seed)

    current = store.load_map()
    size = store.get_world_meta("map_size") or {"cols": cols, "rows": rows}
    new_cols = max(size["cols"], ox + block.cols)
    new_rows = max(size["rows"], oy + block.rows)
    cells = {(h["col"], h["row"]): h for h in current["hexes"]}
    for r in range(new_rows):
        for c in range(new_cols):
            if (c, r) not in cells:
                cells[(c, r)] = {"col": c, "row": r, "terrain": "ocean", "elevation": 0.1, "region_id": None, "feature_id": None, "road": 0}
    for h in block.to_rows():
        cells[(h["col"] + ox, h["row"] + oy)] = {**h, "col": h["col"] + ox, "row": h["row"] + oy}
    roads = current["roads"] + [
        {**road, "path": [[c + ox, r + oy] for c, r in road["path"]]} for road in block.roads
    ]
    store.save_map(
        [{**h, "road": int(bool(h["road"]))} for h in sorted(cells.values(), key=lambda h: (h["row"], h["col"]))],
        roads,
    )
    store.set_world_meta("map_size", {"cols": new_cols, "rows": new_rows})
    for feat_id, (c, r) in block.positions.items():
        ent = store.get_entity(feat_id)
        store.put_entity(ent["kind"], ent["name"], {**ent["data"], "hex": [c + ox, r + oy]}, feat_id)


async def name_new_spots(llm: Any, store: WorldStore, settings: WorldSettings) -> None:
    """Grind spots appear on the new land by themselves (play/grind.py); the model names
    the ones that have no name yet, once."""
    from app.play import grind

    named = dict(store.get_world_meta("grind_spots") or {})
    fresh = [s for s in grind.compute(store) if s["id"] not in named]
    if not fresh:
        return
    k = max((int((store.get_entity(s["region_id"]) or {}).get("data", {}).get("continent", 0) or 0) for s in fresh), default=0)
    out = await ordered(llm, store, settings, f"c{k}:grind", fresh, sc.GrindNames, "spots", prompts.grind_task, _brief_from_codex(store))
    for spot, n in zip(fresh, out.get("spots") or []):
        if (n.get("name") or "").strip():
            named[spot["id"]] = {"name": n["name"].strip(), "description": (n.get("description") or "").strip()}
    store.set_world_meta("grind_spots", named)


async def name_new_bosses(llm: Any, store: WorldStore, settings: WorldSettings) -> None:
    """Lairs appear on the new land by themselves (play/bosses.py); the model names their
    bosses, once."""
    from app.play import bosses

    named = dict(store.get_world_meta("world_bosses") or {})
    fresh = [b for b in bosses.compute(store) if b["id"] not in named]
    if not fresh:
        return
    k = max((int((store.get_entity(b["region_id"]) or {}).get("data", {}).get("continent", 0) or 0) for b in fresh if b.get("region_id")), default=0)
    out = await ordered(llm, store, settings, f"c{k}:bosses", fresh, sc.BossNames, "bosses", prompts.bosses_task, _brief_from_codex(store))
    for boss, n in zip(fresh, out.get("bosses") or []):
        if (n.get("name") or "").strip():
            named[boss["id"]] = {k: " ".join(str(n.get(k) or "").split()) for k in ("name", "title", "description", "attack_name")}
    store.set_world_meta("world_bosses", named)


class ContinentWorker:
    """Builds waiting continents in the background, one model call at a time, while the
    model would otherwise sit idle (or whenever, on its own machine)."""

    def __init__(self, app_state: Any):
        self.app = app_state
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if TICK_S > 0 and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self.tick()
            except Exception:
                log.exception("Building a continent failed")

    def quiet(self, now: float) -> bool:
        llm = self.app.llm
        if two_machines(llm) and hasattr(llm, "gate"):
            return not llm.gate("worldgen").locked()
        busy = getattr(llm, "busy", None)
        if busy and busy():
            return False
        return now - float(getattr(llm, "last_used", 0.0)) >= QUIET_S

    async def tick(self, now: float | None = None) -> int:
        done = 0
        for w in self.app.worlds.list():
            if w["status"] != "ready":
                continue
            store = self.app.worlds.open(w["id"])
            if pending(store) is None:
                continue
            if self.app.jobs.active_for(w["id"]) or not self.quiet(now or time.time()):
                return done
            settings = WorldSettings.model_validate(store.get_meta("settings"))
            if await build_step(self.app.llm, store, settings):
                done += 1
                c = next((x for x in plan(store) if x["status"] == "ready" and x.get("finished_at", 0) >= time.time() - 1), None)
                if c and c["index"]:
                    self.app.events.publish(w["id"], "continent", {"name": c["name"]})
            return done  # one piece of work per tick, so play always gets the model next
        return done
