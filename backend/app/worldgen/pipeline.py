"""World generation, step by step.

LLM steps (each saved to the world's db as soon as it finishes, so a crash or a stopped
LM Studio can be resumed without redoing finished steps):
    overview -> races -> classes -> regions -> factions -> settlements -> points -> npcs -> opening

Code steps (pure, re-runnable):
    assemble -> entities with cross-references matched by name, faction leaders as NPCs
    map      -> hex map from regions/settlements/points (see hexmap.py)
    codex    -> lore entries for the browsable wiki
"""

from __future__ import annotations

from app.llm.structured import job as llm_job

import difflib
import logging
import random
import re
import time
from typing import Any, Awaitable, Callable

from pydantic import BaseModel

from app.llm.structured import LLMService, StructuredOutputError
from app.rules.templates import apply_class_template, apply_race_template
from app.storage.world_store import WorldStore
from app.worldgen import batches, layout, rebuild, scale, sites, territory
from app.worldgen import names as nm
from app.worldgen import prompts, schemas
from app.worldgen.hexmap import MapFeature, MapRegion, generate_map, initial_reveal
from app.worldgen.settings import WorldSettings

log = logging.getLogger(__name__)

PENDING = "npcs_pending"  # settlement data: its people are written on the first visit
MAP_BUILT = "map_built"  # meta: the map is drawn; a resume keeps it (and the player's paint)


def _took(seconds: float) -> str:
    if seconds < 60:
        return f"{round(seconds)} s"
    m = round(seconds / 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


class PausedForReview(Exception):
    """Raised inside ``run`` when a step waits for the player to look it over."""

    def __init__(self, step: str):
        super().__init__(step)
        self.step = step

STEPS: list[tuple[str, str]] = [
    ("overview", "Imagining the world"),
    ("races", "Creating peoples"),
    ("classes", "Creating classes"),
    ("regions", "Shaping regions"),
    ("factions", "Founding factions"),
    ("settlements", "Building settlements"),
    ("points", "Hiding ruins and dungeons"),
    ("sites", "Dotting the land with farms, camps and shrines"),
    ("nature", "Growing plants and animals, and the foes of the wilds"),
    ("statuses", "Inventing statuses"),
    ("rulebook", "Balancing the world's numbers"),
    ("fr_peoples", "Setting the numbers of peoples and classes"),
    ("fr_foes", "Setting the numbers of foes"),
    ("opening", "Writing the opening"),
    ("npcs", "Populating the starting town"),
    ("materials", "Naming materials and trades"),
    ("map", "Drawing the hex map"),
    ("grind", "Marking grind spots"),
    ("bosses", "Waking the great foes"),
    ("relics", "Hiding the relics"),
    ("codex", "Writing the lore codex"),
]

# The steps that make long lists, asked for in batches (app/worldgen/batches.py).
LIST_SCHEMAS: dict[str, type[BaseModel]] = {
    "races": schemas.RaceList,
    "classes": schemas.ClassList,
    "regions": schemas.RegionList,
    "factions": schemas.FactionList,
    "settlements": schemas.SettlementList,
    "points": schemas.PointList,
}

# The continent's pools of living things (app/worldgen/nature.py).
POOLS: dict[str, type[BaseModel]] = {
    "plants": schemas.PlantPool,
    "animals": schemas.AnimalPool,
    "foes": schemas.FoePool,
}

ProgressFn = Callable[[str, str, str], Awaitable[None] | None]


class NameMatcher:
    """Matches a name the LLM wrote to one we know ("the Ashen Vale" -> "Ashen Vale")."""

    def __init__(self, names_to_ids: dict[str, str]):
        self.ids = {self._norm(n): i for n, i in names_to_ids.items()}

    @staticmethod
    def _norm(name: str) -> str:
        name = re.sub(r"^(the|a|an)\s+", "", name.strip().lower())
        return re.sub(r"[^a-z0-9 ]+", "", name).strip()

    def match(self, name: str | None) -> str | None:
        if not name:
            return None
        key = self._norm(name)
        if not key or key in ("none", "no faction", "n/a", "independent"):
            return None
        if key in self.ids:
            return self.ids[key]
        for known, entity_id in self.ids.items():
            if len(key) >= 4 and (key in known or known in key):
                return entity_id
        close = difflib.get_close_matches(key, list(self.ids), n=1, cutoff=0.78)
        return self.ids[close[0]] if close else None


class WorldGenerator:
    def __init__(
        self,
        llm: LLMService,
        store: WorldStore,
        settings: WorldSettings,
        on_progress: ProgressFn | None = None,
    ):
        self.llm = llm
        self.store = store
        self.settings = settings
        self.on_progress = on_progress
        self.state: dict[str, Any] = {}
        self.seed = (
            settings.seed if settings.seed is not None else random.randrange(2**31)
        )

    async def _progress(self, step: str, status: str, message: str = "") -> None:
        # How long each step took, kept for the World builder panel (a resumed step adds up).
        started = getattr(self, "_step_started", None)
        if started is None:
            started = self._step_started = {}
        if status == "running" and step not in started:
            started[step] = time.time()
        elif status == "done" and step in started:
            took = time.time() - started.pop(step)
            times = dict(self.store.get_meta("step_seconds") or {})
            times[step] = round(float(times.get(step, 0)) + took, 1)
            self.store.set_meta("step_seconds", times)
            if not message and took >= 1:
                message = f"took {_took(took)}"
        if self.on_progress:
            result = self.on_progress(step, status, message)
            if result is not None:
                await result

    async def _llm_step(
        self, key: str, schema: type[BaseModel], task: str, context: str = ""
    ) -> dict[str, Any]:
        cached = self.store.get_meta(f"gen:{key}")
        if cached is not None:
            return cached
        task = prompts.with_guidance(task, self.store.get_meta(f"guide:{key.split(':')[0]}"))
        content = (
            f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task
        )
        messages = [
            {"role": "system", "content": prompts.system_prompt(self.settings)},
            {"role": "user", "content": content},
        ]
        result = await self.llm.generate_json("worldgen", schema, messages)
        data = result.model_dump(mode="json")
        self._trim(key, data)
        self.store.set_meta(f"gen:{key}", data)
        return data

    def site_plan(self) -> list[dict[str, Any]]:
        """The small sites to make (sites.py): region and kind of each."""
        return sites.plan(self.state["regions"]["regions"], self.settings.counts["sites"], self._spot_seed())

    async def _sites(self) -> dict[str, Any]:
        """Names for the small sites, a batch at a time; a site the model skipped gets a
        plain name from its kind."""
        plan = self.site_plan()
        if not plan:
            return {"sites": []}
        ask = self._asker("sites", schemas.SiteNames, prompts.brief(self.state, include=("overview", "regions")))
        return await batches.in_order(
            self.store, "sites", "sites", plan, scale.PER_CALL["sites"], lambda chunk: ask(sites.names_task(chunk))
        )

    def _spot_seed(self) -> int:
        """The seed that spreads the regions: fixed at the first run, so re-rolling the map
        keeps every region where the model was told it is."""
        seed = self.store.get_meta("layout_seed")
        if seed is None:
            seed = self.seed
            self.store.set_meta("layout_seed", seed)
        return seed

    def _regions_task(self, k: int, made: list[dict[str, Any]]) -> str:
        """A batch of regions: the code has already spread one spot per region over the
        continent (layout.py), and this batch's regions go in the next spots."""
        slots = rebuild.free_slots(self.store, made, k)
        if slots is None:
            where = layout.spots(len(made) + k, self._spot_seed())[len(made) :]
        else:  # a rebuild: kept regions hold their old places (rebuild.py)
            every = layout.spots(max(slots, default=0) + 1, self._spot_seed())
            where = [every[i] for i in slots]
        line = lambda r: f"{r['name']} ({r.get('biome', '')}, danger {r.get('danger_level', '')})"  # noqa: E731
        return prompts.more(prompts.regions_task(self.settings, k) + layout.places_task(where), [line(x) for x in made])

    def _spread_task(self, kind: str, k: int, made: list[dict[str, Any]], line: Callable[[dict[str, Any]], str]) -> str:
        """A batch of settlements ("towns") or places: the next k of the region-by-region
        share-out (sites.py), so every region gets its own."""
        regions = self.state["regions"]["regions"]
        total = self.settings.counts["settlements" if kind == "towns" else "points"]
        slots = (sites.town_slots if kind == "towns" else sites.place_slots)(regions, total)
        chunk = rebuild.remaining(slots, made)[:k] or [r["name"] for r in regions][:k]
        if kind == "towns":
            task = prompts.settlements_task(self.settings, k) + sites.where_task(chunk, self._rulers())
        else:
            task = prompts.points_task(self.settings, k) + sites.where_task(chunk)
        return prompts.more(task, [line(x) for x in made])

    def _rulers(self) -> dict[str, str | None]:
        """Who holds each region at the start (territory.py), from the drafts."""
        regions = layout.place_regions(self.state["regions"]["regions"], self._spot_seed())
        return territory.by_name(regions, self.state["factions"]["factions"], self._spot_seed())

    def _taken(self) -> list[str]:
        """Every name the world has so far (gods, peoples, classes, regions, factions, towns,
        places, statuses), so a new thing never shares one."""
        st = self.state
        out = [d.get("name", "") for d in (st.get("overview") or {}).get("pantheon") or []]
        for key in ("races", "classes", "regions", "factions", "settlements", "points", "statuses", *POOLS):
            out += [x.get("name", "") for x in (st.get(key) or {}).get(key) or []]
        out += [n for x in ((st.get("overview") or {}).get("name"),) if x for n in (x,)]
        out += [f.get("leader_name", "") for f in (st.get("factions") or {}).get("factions") or []]
        return out

    def _asker(self, key: str, schema: type[BaseModel], context: str) -> batches.AskFn:
        """One model call for a batch of step ``key``, with the player's guidance for it."""

        async def ask(task: str) -> dict[str, Any]:
            task = prompts.with_guidance(task, self.store.get_meta(f"guide:{key}"))
            messages = [
                {"role": "system", "content": prompts.system_prompt(self.settings)},
                {"role": "user", "content": f"ESTABLISHED SO FAR:\n{context}\n\nTASK:\n{task}" if context else task},
            ]
            return (await self.llm.generate_json("worldgen", schema, messages)).model_dump(mode="json")

        return ask

    async def _remake_statuses(self, missing: int, st: dict[str, Any]) -> None:
        """Statuses the game's checks left out (too strong, or doing nothing in a fight) get
        one more try, told why. Whatever passes this time is added; the rest stay out."""
        from app.worldgen import statuses as wst

        if missing <= 0 or self.store.get_meta("statuses_remade"):
            return
        why = "; ".join((self.store.get_world_meta(wst.NOTES) or [])[:8])
        have = ", ".join(d["name"] for d in wst.of(self.store))
        task = (
            prompts.statuses_task(missing)
            + f"\nThese were left out by the game's checks, so avoid what went wrong: {why}. "
            "Every part must do something in a fight. Already made (don't repeat): " + have + "."
        )
        ask = self._asker("statuses", schemas.StatusList, prompts.brief(st, include=("overview", "races", "classes")))
        try:
            wst.add(self.store, await ask(task), 0)
        except StructuredOutputError:
            log.warning("Remaking left-out statuses failed; going on without them")
        self.store.set_meta("statuses_remade", True)

    async def _checkpoint(self, step: str) -> None:
        """With "Review each step" on, stop after a step until the player approves it
        (app/worldgen/review.py). Approved steps, and every step with review off, go on."""
        if not self.settings.review_steps:
            return
        if self.store.get_meta(f"approved:{step}"):
            return
        await self._progress(step, "done", "waiting for your review")
        raise PausedForReview(step)

    async def run(self) -> None:
        s = self.settings
        n = s.counts
        st = self.state
        self.store.set_meta("settings", s.model_dump(mode="json"))
        self.store.set_meta("status", "generating")
        if self.store.get_meta("seed") is None:
            self.store.set_meta("seed", self.seed)
        self.seed = self.store.get_meta("seed")
        started = time.time()
        from app.rules import rulebook

        rulebook.activate(self.store.get_world_meta("rulebook"))

        # (key, task for n, what the model sees of the world, how to show what's made so far)
        lists: list[tuple[str, Callable[[int], str], tuple[str, ...], Callable[[dict[str, Any]], str]]] = [
            ("races", lambda k: prompts.races_task(s, k), ("overview",), lambda r: r["name"]),
            ("classes", lambda k: prompts.classes_task(s, k), ("overview", "races"), lambda c: f"{c['name']} ({c.get('role', '')})"),
            ("regions", None, ("overview", "races"),
             lambda r: f"{r['name']} ({r.get('biome', '')}, {r.get('location', '')}, danger {r.get('danger_level', '')})"),
            ("factions", lambda k: prompts.factions_task(s, k), ("overview", "races", "regions"),
             lambda f: f"{f['name']} ({f.get('kind', '')}, based in {f.get('home_region', '')})"),
            ("settlements", "towns", ("overview", "races", "regions", "factions"),
             lambda t: f"{t['name']} ({t.get('kind', '')} in {t.get('region', '')})"),
            ("points", "places", ("overview", "regions", "factions"),
             lambda p: f"{p['name']} ({p.get('kind', '')} in {p.get('region', '')})"),
        ]  # fmt: skip
        try:
            await self._progress("overview", "running")
            st["overview"] = await self._llm_step("overview", schemas.WorldOverview, prompts.overview_task(s))
            await self._progress("overview", "done")
            await self._checkpoint("overview")
            for key, task, include, line in lists:
                await self._progress(key, "running")
                st[key] = await batches.make_list(
                    self.store,
                    key,
                    key,
                    n[key],
                    self._regions_task if key == "regions"
                    else (lambda k, made, kind=task, line=line: self._spread_task(kind, k, made, line))
                    if isinstance(task, str)
                    else (lambda k, made, task=task, line=line: prompts.more(task(k), [line(x) for x in made])),
                    self._asker(key, LIST_SCHEMAS[key], prompts.brief(st, include=include)),
                    taken=self._taken(),
                )
                self._after_list(key)
                if key == "factions":  # no two leaders named alike (four Valeriuses in one world)
                    renamed = nm.distinct_leaders(st[key][key], st["races"]["races"], random.Random(f"{self.seed}:leaders"))
                    if renamed:
                        log.info("Leaders renamed so they sound apart: %s", "; ".join(renamed))
                        self.store.set_meta("gen:factions", st[key])
                await self._progress(key, "done")
                await self._checkpoint(key)

            await self._progress("sites", "running")
            st["sites"] = await self._sites()
            await self._progress("sites", "done")
            await self._checkpoint("sites")

            from app.worldgen import nature

            # The continent's plants, animals and foes: three pools, a batch at a time,
            # each batch aimed at the lands with the fewest so far; then shared out.
            await self._progress("nature", "running")
            regions_now = st["regions"]["regions"]
            context = prompts.brief(st, include=("overview", "regions"))
            for kind in POOLS:
                st[kind] = await batches.make_list(
                    self.store,
                    kind,
                    kind,
                    n[kind],
                    lambda k, made, kind=kind: prompts.more(
                        prompts.pool_task(kind, k, *nature.focus(regions_now, made)), [x["name"] for x in made]
                    ),
                    self._asker("nature", POOLS[kind], context),
                    taken=self._taken(),
                )
                rebuild.relink(self.store, kind, st[kind][kind])
            nature.settle_pools(self.store, regions_now, {k: st[k][k] for k in POOLS}, self._spot_seed())
            await self._progress("nature", "done")
            await self._checkpoint("nature")

            if s.invented_statuses:
                await self._progress("statuses", "running")
                st["statuses"] = await batches.make_list(
                    self.store,
                    "statuses",
                    "statuses",
                    n["statuses"],
                    lambda k, made: prompts.more(prompts.statuses_task(k), [f"{x['name']} (like {x.get('like', '')})" for x in made]),
                    self._asker("statuses", schemas.StatusList, prompts.brief(st, include=("overview", "races", "classes"))),
                    taken=self._taken(),
                )
                rebuild.relink(self.store, "statuses", st["statuses"]["statuses"])
                from app.worldgen import statuses as wst

                kept = wst.settle(self.store, st["statuses"])
                await self._remake_statuses(len(st["statuses"]["statuses"]) - len(kept), st)
                await self._progress("statuses", "done")
                await self._checkpoint("statuses")
            else:
                await self._progress("statuses", "done", "the game's own statuses")

            if s.has("free_rein"):
                from app.worldgen import freerein

                await self._progress("rulebook", "running", "writing, simulating and revising; this can take a while")
                await freerein.write_rulebook(
                    self.llm,
                    self.store,
                    s,
                    prompts.brief(st, include=("overview", "races", "classes")),
                    prompts.system_prompt(s),
                )
                await self._progress("rulebook", "done")
                await self._checkpoint("rulebook")
            else:
                await self._progress("rulebook", "done", "standard numbers (free rein is off)")

            if s.has("free_rein"):
                from app.worldgen import fr_peoples

                await self._progress("fr_peoples", "running", "writing and simulating every class; this can take a while")
                await fr_peoples.write_numbers(
                    self.llm,
                    self.store,
                    st["classes"]["classes"],
                    st["races"]["races"],
                    prompts.brief(st, include=("overview", "races", "classes")),
                    prompts.system_prompt(s),
                )
                await self._progress("fr_peoples", "done")
                await self._checkpoint("fr_peoples")
            else:
                await self._progress("fr_peoples", "done", "tested templates (free rein is off)")

            if s.has("free_rein"):
                from app.worldgen import fr_foes

                await self._progress("fr_foes", "running")
                await fr_foes.write_foes(
                    self.llm, self.store, [{"foes": st["foes"]["foes"]}],
                    prompts.brief(st, include=("overview", "regions")), prompts.system_prompt(s),
                )
                await self._progress("fr_foes", "done")
                await self._checkpoint("fr_foes")
            else:
                await self._progress("fr_foes", "done", "standard foes (free rein is off)")

            await self._progress("opening", "running")
            names = [t["name"] for t in st["settlements"]["settlements"]]
            st["opening"] = await self._llm_step(
                "opening",
                schemas.Opening,
                prompts.opening_task(names),
                prompts.brief(
                    st, include=("overview", "regions", "factions", "settlements")
                ),
            )
            await self._progress("opening", "done")
            await self._checkpoint("opening")

            # Only the starting town's people now; every other town's are written on the
            # party's first visit (app/worldgen/people.py).
            await self._progress("npcs", "running")
            st["npcs"] = await self._npcs()
            if rebuild.to_touch(self.store):  # a rebuild: kept words that name something gone
                await self._progress("npcs", "running", "touching up kept entries that name something made again")
                await rebuild.touch_up(
                    self.llm, self.store, s, prompts.brief(st, include=("overview", "races", "regions", "factions", "settlements"))
                )
                for key in list(st):
                    fresh = self.store.get_meta(f"gen:{key}" if key != "npcs" else "gen:npcs:0")
                    if fresh is not None:
                        st[key] = fresh
            await self._progress("npcs", "done")
            await self._checkpoint("npcs")

            await self._progress("materials", "running")
            await name_materials(self.llm, self.store, s, st)
            await self._progress("materials", "done")
            await self._checkpoint("materials")

            await self._progress("map", "running")
            if not self.store.get_meta(MAP_BUILT):
                ids = self.assemble()
                if not rebuild.restore_map(self.store, ids):  # a rebuild may keep the old map
                    self.build_map(ids)
                self.store.set_meta(MAP_BUILT, True)
            await self._progress("map", "done")
            await self._checkpoint("map")

            await self._progress("grind", "running")
            await name_grind_spots(self.llm, self.store, s, st)
            await self._progress("grind", "done")
            await self._checkpoint("grind")

            await self._progress("bosses", "running")
            await name_bosses(self.llm, self.store, s, st)
            await self._progress("bosses", "done")
            await self._checkpoint("bosses")

            await self._progress("relics", "running")
            await write_relics(self.llm, self.store, s, st)
            await self._progress("relics", "done")
            await self._checkpoint("relics")

            await self._progress("codex", "running")
            self.build_codex({})
            rebuild.carry_over(self.store)
            await self._progress("codex", "done")
        except PausedForReview as paused:
            self.store.set_meta("status", "review")
            self.store.set_meta("review", {"step": paused.step})
            self.store.set_meta("error", None)
            return
        except Exception as exc:
            self.store.set_meta("status", "failed")
            self.store.set_meta("error", str(exc))
            raise
        from app.worldgen import continents

        continents.start(self.store, s)
        self.store.set_meta("status", "ready")
        self.store.set_meta("review", None)
        self.store.set_meta("error", None)
        self.store.set_meta("generation_seconds", round(time.time() - started, 1))
        self.store.log_event("world_created", {"seed": self.seed})

    def _after_list(self, key: str) -> None:
        """A rebuild (rebuild.py): kept regions back in their places, and kept things that
        named something made again now name what took its place."""
        st = self.state
        if key == "regions" and self.store.get_meta(rebuild.SLOTS):
            st["regions"] = {**st["regions"], "regions": rebuild.order_regions(self.store, st["regions"]["regions"])}
            self.store.set_meta("gen:regions", st["regions"])
        rebuild.relink(self.store, key, st[key][key])
        for target, _ in rebuild.REFS.get(key, []):
            if target in st and self.store.get_meta(f"gen:{target}") is not None:
                st[target] = self.store.get_meta(f"gen:{target}")

    def _trim(self, key: str, data: dict[str, Any]) -> None:
        """Drop extras if the model made more than asked (fewer is accepted). Only fresh
        replies are trimmed, so entries the player adds at a review stay."""
        if key in ("races", "classes", "regions", "factions", "settlements", "points", "statuses"):
            data[key] = data[key][: self.settings.counts[key]]

    def _start_town(self) -> dict[str, Any]:
        towns = self.state["settlements"]["settlements"]
        match = NameMatcher({t["name"]: str(i) for i, t in enumerate(towns)}).match(
            self.state["opening"]["starting_settlement"]
        )
        return towns[int(match)] if match is not None else towns[0]

    async def _npcs(self) -> dict[str, Any]:
        st = self.state
        towns = [self._start_town()]
        races = [r["name"] for r in st["races"]["races"]]
        factions = [f["name"] for f in st["factions"]["factions"]]
        context = prompts.brief(st, include=("overview", "factions"))
        rng = random.Random(f"{self.seed}:names")
        leaders = {nm.stem(f.get("leader_name", "")) for f in st["factions"]["factions"]}
        pool = {
            r["name"]: nm.Namer(r.get("sample_names") or []).make(rng, 4, openings=leaders)
            for r in st["races"]["races"]
            if r.get("sample_names")
        }
        npcs: list[dict[str, Any]] = []
        batch = 4  # settlements per call keeps replies short for a small model
        for i in range(0, len(towns), batch):
            chunk = towns[i : i + batch]
            rulers = self._rulers()
            homes = {f["name"]: f.get("home_region") for f in st["factions"]["factions"]}
            told, counts = [], []
            for t in chunk:
                ruler = rulers.get(t.get("region", ""))
                capital = t.get("kind") == "city" and bool(ruler) and NameMatcher._norm(homes.get(ruler) or "") == NameMatcher._norm(t.get("region", ""))
                told.append({**t, "kind": "capital city" if capital else t.get("kind", ""), "ruler": ruler if t.get("kind") == "city" else None})
                counts.append(scale.townsfolk(t.get("kind", ""), capital, self.settings.npcs_per_settlement))
            kept = self.store.get_meta(f"part:npcs:{i // batch}") or []
            want = counts[0]
            if kept:  # a rebuild keeps some of them: ask only for the rest
                counts = [max(1, want - len(kept))] + counts[1:]
            data = await self._llm_step(
                f"npcs:{i // batch}",
                schemas.NPCList,
                prompts.npcs_task(told, counts, races, factions, pool),
                context,
            )
            if kept:
                data = rebuild.merge_people(self.store, data, want)
                self.store.set_meta(f"gen:npcs:{i // batch}", data)
            # Remember which towns this batch was for, to repair bad settlement names.
            for npc in data["npcs"]:
                npc["_batch_towns"] = [t["name"] for t in chunk]
            npcs.extend(data["npcs"])
        return {"npcs": npcs}

    # ---- code-only steps -------------------------------------------------------

    def assemble(self) -> dict[str, dict[str, str]]:
        """Write every entity to the db with references resolved to ids.

        Returns ``{kind: {name: id}}``.
        """
        st = self.state
        store = self.store
        rng = random.Random(self.seed)
        for kind in (
            "deity",
            "race",
            "class",
            "region",
            "faction",
            "settlement",
            "poi",
            "npc",
        ):
            store.clear_entities(kind)
        ids: dict[str, dict[str, str]] = {
            k: {}
            for k in (
                "deity",
                "race",
                "class",
                "region",
                "faction",
                "settlement",
                "poi",
                "npc",
            )
        }

        def put(kind: str, data: dict[str, Any]) -> str | None:
            name = data["name"].strip()
            if NameMatcher._norm(name) in {NameMatcher._norm(x) for x in ids[kind]}:
                return None  # duplicate name, skip
            entity_id = store.put_entity(kind, name, data)
            ids[kind][name] = entity_id
            return entity_id

        ov = st["overview"]
        store.set_meta("overview", {k: v for k, v in ov.items() if k != "pantheon"})
        for d in ov.get("pantheon", []):
            put("deity", d)
        from app.worldgen.fr_peoples import own

        for r in st["races"]["races"]:
            put("race", apply_race_template({**r, **(own(store, "race", r["name"]) or {})}))
        from app.play.cards import gimmicks as gm

        for c in gm.assign(st["classes"]["classes"]):  # each class its own deck gimmick
            put("class", apply_class_template({**c, **(own(store, "class", c["name"]) or {})}))
        from app.worldgen import nature

        life = store.get_world_meta(nature.META) or {}
        for r in layout.place_regions(st["regions"]["regions"], self._spot_seed()):
            put("region", nature.with_beasts(r, life))

        regions = NameMatcher(ids["region"])
        region_ids = list(ids["region"].values())
        faction_names = [f["name"] for f in st["factions"]["factions"]]
        # Factions first pass: ids exist before rivals are resolved.
        for f in st["factions"]["factions"]:
            f = dict(f)
            f["home_region_id"] = regions.match(f["home_region"]) or rng.choice(
                region_ids
            )
            put("faction", f)
        factions = NameMatcher(ids["faction"])
        for name, fid in ids["faction"].items():
            ent = store.get_entity(fid)
            data = ent["data"]
            data["rival_ids"] = sorted(
                {
                    r
                    for r in (factions.match(x) for x in data.get("rivals", []))
                    if r and r != fid
                }
            )
            store.put_entity("faction", name, data, fid)

        # Who holds each region at the start; a town is ruled by its region's holder.
        holder = {
            ids["region"].get(r.strip()): ids["faction"].get(f.strip()) if f else None
            for r, f in self._rulers().items()
        }
        for rid, fid in holder.items():
            if rid and fid:
                ent = store.get_entity(rid)
                store.put_entity("region", ent["name"], {**ent["data"], "claimed_by": fid}, rid)
        races = NameMatcher(ids["race"])
        race_ids = list(ids["race"].values())
        for t in st["settlements"]["settlements"]:
            t = dict(t)
            t["region_id"] = regions.match(t["region"]) or rng.choice(region_ids)
            t["ruling_faction_id"] = holder.get(t["region_id"])
            t["race_ids"] = sorted(
                {r for r in (races.match(x) for x in t["main_races"]) if r}
            ) or [rng.choice(race_ids)]
            put("settlement", t)
        for p in st["points"]["points"]:
            p = dict(p)
            p["region_id"] = regions.match(p["region"]) or rng.choice(region_ids)
            put("poi", p)
        for site in sites.entities(self.site_plan(), (st.get("sites") or {}).get("sites") or [], self._taken()):
            site["region_id"] = regions.match(site["region"]) or rng.choice(region_ids)
            put("poi", site)

        towns = NameMatcher(ids["settlement"])
        town_ids = list(ids["settlement"].values())
        for npc in st["npcs"]["npcs"]:
            npc = dict(npc)
            batch_towns = npc.pop("_batch_towns", [])
            npc["race_id"] = races.match(npc["race"]) or rng.choice(race_ids)
            # Only towns this batch was written for: with many towns, a misspelt name could
            # otherwise land close to some other town's.
            mine = NameMatcher({t: ids["settlement"][t] for t in ids["settlement"] if t in batch_towns})
            npc["settlement_id"] = (
                (mine.match(npc["settlement"]) if batch_towns else towns.match(npc["settlement"]))
                or (towns.match(rng.choice(batch_towns)) if batch_towns else None)
                or rng.choice(town_ids)
            )
            npc["faction_id"] = factions.match(npc["faction"])
            put("npc", npc)

        # Every faction leader should exist as an NPC the player can meet.
        npcs = NameMatcher(ids["npc"])
        for name, fid in list(ids["faction"].items()):
            data = store.get_entity(fid)["data"]
            leader_id = npcs.match(data["leader_name"])
            if leader_id is None:
                home = [store.get_entity(t) for t in town_ids]
                local = [
                    t["id"]
                    for t in home
                    if t and t["data"]["region_id"] == data["home_region_id"]
                ]
                leader_id = put(
                    "npc",
                    {
                        "name": data["leader_name"],
                        "race": "",
                        "race_id": rng.choice(race_ids),
                        "occupation": data["leader_title"] or "leader",
                        "settlement": "",
                        "settlement_id": rng.choice(local or town_ids),
                        "faction": name,
                        "faction_id": fid,
                        "alignment": data["alignment"],
                        "personality": "",
                        "appearance": "",
                        "wants": data["goals"][0] if data["goals"] else "",
                        "secret": "",
                        "stub": True,  # the DM fleshes this NPC out on first meeting
                    },
                )
                npcs = NameMatcher(ids["npc"])
            data["leader_id"] = leader_id
            store.put_entity("faction", name, data, fid)

        opening = dict(st["opening"])
        start_id = towns.match(opening["starting_settlement"])
        if start_id is None:  # the town the starting townsfolk were written for
            start_id = towns.match(self._start_town()["name"])
        if start_id is None:
            safest = min(
                town_ids,
                key=lambda t: store.get_entity(
                    store.get_entity(t)["data"]["region_id"]
                )["data"]["danger_level"],
            )
            start_id = safest
        opening["starting_settlement_id"] = start_id
        store.set_meta("opening", opening)
        # Other towns get their people on the party's first visit.
        for tid in town_ids:
            if tid != start_id:
                t = store.get_entity(tid)
                store.put_entity("settlement", t["name"], {**t["data"], PENDING: True}, tid)
        return ids

    def build_map(self, ids: dict[str, dict[str, str]]) -> None:
        store = self.store
        regions = [
            MapRegion(
                id=e["id"], biome=e["data"]["biome"], location=e["data"]["location"], spot=e["data"].get("spot")
            )
            for e in store.list_entities("region")
        ]
        features = [
            MapFeature(
                id=e["id"],
                region_id=e["data"]["region_id"],
                kind=e["data"]["kind"],
                is_settlement=True,
            )
            for e in store.list_entities("settlement")
        ] + [
            MapFeature(
                id=e["id"],
                region_id=e["data"]["region_id"],
                kind=e["data"]["kind"],
                is_settlement=False,
            )
            for e in store.list_entities("poi")
        ]
        hexmap = generate_map(
            regions, features, size=self.settings.world_size, seed=self.seed
        )
        store.save_map(hexmap.to_rows(), hexmap.roads)
        for feat_id, (c, r) in hexmap.positions.items():
            ent = store.get_entity(feat_id)
            ent["data"]["hex"] = [c, r]
            store.put_entity(ent["kind"], ent["name"], ent["data"], feat_id)
        store.set_meta("map_size", {"cols": hexmap.cols, "rows": hexmap.rows})
        opening = store.get_meta("opening")
        start = hexmap.positions[opening["starting_settlement_id"]]
        store.set_meta(
            "start",
            {"settlement_id": opening["starting_settlement_id"], "hex": list(start)},
        )
        store.set_meta("party", {"hex": list(start)})
        store.set_meta("revealed", initial_reveal(hexmap, start))
        store.set_meta(MAP_BUILT, True)

    def build_codex(self, ids: dict[str, dict[str, str]]) -> None:
        from app.worldgen.codex import build_codex

        build_codex(self.store)
        from app.worldgen import statuses as wst

        wst.codex(self.store)
        from app.worldgen import nature

        nature.codex(self.store)
        from app.play import bosses

        bosses.codex(self.store)
        from app.play import relics

        relics.codex(self.store)
        from app.worldgen import freerein

        freerein.report(self.store)


async def name_materials(llm: LLMService, store: WorldStore, settings: WorldSettings, st: dict[str, Any] | None = None) -> None:
    """The materials step: the world's metals, woods, fish, herbs and game in six tiers, and
    with the "generated" skills option, the world's own names for the twelve skills.
    Code gives every material its numbers. Also run later for worlds made before skills."""

    async def ask(key: str, schema: type[BaseModel], task: str) -> dict[str, Any]:
        cached = store.get_meta(f"gen:{key}")
        if cached is not None:
            return cached
        brief = prompts.brief(st, include=("overview", "regions")) if st else _brief_from_codex(store)
        task = prompts.with_guidance(task, store.get_meta("guide:materials"))
        messages = [
            {"role": "system", "content": prompts.system_prompt(settings)},
            {"role": "user", "content": f"ESTABLISHED SO FAR:\n{brief}\n\nTASK:\n{task}"},
        ]
        with llm_job("names"):
            data = (await llm.generate_json("worldgen", schema, messages)).model_dump(mode="json")
        store.set_meta(f"gen:{key}", data)
        return data

    mats = await ask("materials", schemas.MaterialList, prompts.materials_task())
    store.set_world_meta("materials", {k: v for k, v in mats.items() if isinstance(v, list)})
    coin = " ".join(str(mats.get("coin") or "").split())[:24]
    store.set_world_meta("coin", coin if coin and coin.lower() != "gold" else None)
    if settings.skills == "generated":
        names = await ask("skill_names", schemas.SkillNames, prompts.skills_task())
        store.set_world_meta("skill_names", [{"id": x["slot"], "name": x["name"], "text": x["text"]} for x in names["skills"]])


async def ordered(
    llm: LLMService,
    store: WorldStore,
    settings: WorldSettings,
    key: str,
    items: list[dict[str, Any]],
    schema: type[BaseModel],
    list_key: str,
    task: Callable[[list[dict[str, Any]]], str],
    brief: str,
    guide: str | None = None,
) -> dict[str, Any]:
    """Words for each of ``items`` in order (spot names, boss names), asked for a batch at
    a time (``scale.PER_CALL[key]``), cached as ``gen:<key>``."""
    from app.worldgen import scale

    guidance = store.get_meta(f"guide:{guide or key.split(':')[-1]}")

    async def ask(chunk: list[dict[str, Any]]) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": prompts.system_prompt(settings)},
            {"role": "user", "content": f"ESTABLISHED SO FAR:\n{brief}\n\nTASK:\n{prompts.with_guidance(task(chunk), guidance)}"},
        ]
        with llm_job("names"):
            return (await llm.generate_json("worldgen", schema, messages)).model_dump(mode="json")

    return await batches.in_order(store, key, list_key, items, scale.PER_CALL.get(key.split(":")[-1], 10), ask)


async def name_grind_spots(
    llm: LLMService, store: WorldStore, settings: WorldSettings, st: dict[str, Any] | None = None
) -> None:
    """The grind step: the code places each region's grind spots (app/play/grind.py); the
    model names them, once. A spot it skips keeps a name from the code."""
    from app.play import grind

    spots = grind.compute(store)
    if not spots:
        return
    brief = prompts.brief(st, include=("overview", "regions")) if st else _brief_from_codex(store)
    cached = await ordered(llm, store, settings, "grind", spots, schemas.GrindNames, "spots", prompts.grind_task, brief)
    named = {}
    for spot, n in zip(spots, cached.get("spots") or []):
        if (n.get("name") or "").strip():
            named[spot["id"]] = {"name": n["name"].strip(), "description": (n.get("description") or "").strip()}
    store.set_world_meta("grind_spots", named)


def _boss_words(n: dict[str, Any]) -> dict[str, str]:
    """A boss's words from the model, tidied: a scrap of an attack ("a") is left to the code."""
    words = {k: " ".join(str(n.get(k) or "").split()) for k in ("name", "title", "description", "attack_name")}
    if len(words["attack_name"].removeprefix("a ").removeprefix("an ").strip()) < 3:
        words["attack_name"] = ""
    return words


async def name_bosses(
    llm: LLMService, store: WorldStore, settings: WorldSettings, st: dict[str, Any] | None = None
) -> None:
    """The bosses step: the code places a lair in every region and the world bosses'
    lairs (app/play/bosses.py); the model names them, once. A boss it skips keeps a name
    from the code."""
    from app.play import bosses

    found = bosses.compute(store)
    if not found:
        return
    brief = prompts.brief(st, include=("overview", "regions")) if st else _brief_from_codex(store)
    cached = await ordered(llm, store, settings, "bosses", found, schemas.BossNames, "bosses", prompts.bosses_task, brief)
    named = {}
    for boss, n in zip(found, cached.get("bosses") or []):
        if (n.get("name") or "").strip():
            named[boss["id"]] = _boss_words(n)
    store.set_world_meta("world_bosses", named)


async def write_relics(
    llm: LLMService, store: WorldStore, settings: WorldSettings, st: dict[str, Any] | None = None
) -> None:
    """The relics step: the code places the quest relics and decides every relic's power
    (app/play/relics.py); the model writes their names and legends, once."""
    from app.play import relics as rel
    from app.play.cards import gear

    places = rel.places(store)
    cached = store.get_meta("gen:relics")
    if cached is None:
        quest = [{**r, "power": gear.PASSIVES[r["passive"]].format(n="some", s="s") + " Also +1 to every check"} for r in places]
        curios = [{"text": rel._curio_text(c)} for c in rel.collection_slots()]
        uber = [{"text": rel.UBER[k]["text"]} for k in rel.UBER_ORDER]
        brief = prompts.brief(st, include=("overview", "regions")) if st else _brief_from_codex(store)
        task = prompts.with_guidance(prompts.relics_task(quest, curios, uber), store.get_meta("guide:relics"))
        messages = [
            {"role": "system", "content": prompts.system_prompt(settings)},
            {"role": "user", "content": f"ESTABLISHED SO FAR:\n{brief}\n\nTASK:\n{task}"},
        ]
        with llm_job("names"):
            cached = (await llm.generate_json("worldgen", schemas.RelicWords, messages)).model_dump(mode="json")
        store.set_meta("gen:relics", cached)
    clean = {
        key: [{k: " ".join(str(v or "").split()) for k, v in item.items()} for item in (cached.get(key) or [])]
        for key in ("quest", "collection", "uber")
    }
    store.set_world_meta("relics", clean)


def _brief_from_codex(store: WorldStore) -> str:
    """For a world made before this step: its overview and regions, from what's stored."""
    ov = store.get_world_meta("overview") or {}
    regions = "; ".join(f"{e['name']} ({e['data'].get('biome', '')})" for e in store.list_entities("region"))
    return f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n{(ov.get('premise') or '')[:600]}\nREGIONS: {regions}"
