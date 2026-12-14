"""The map and names match the world's words (from a real Epic world, 2026-12-13)."""

import collections
import random

from app.worldgen import hexmap as hm
from app.worldgen import names as nm
from app.worldgen import prompts
from app.worldgen.settings import WorldSettings


def _map(biomes):
    regions = [hm.MapRegion(id=f"r{i}", biome=b, location="center", spot=s) for i, (b, s) in enumerate(biomes)]
    return hm.generate_map(regions, [], size="large", seed=7), regions


def _share(m, rid):
    c = collections.Counter(t for h, t in m.terrain.items() if m.region.get(h) == rid)
    return c, sum(c.values())


def test_coast_regions_get_water_and_isles_and_mountains_get_peaks():
    m, regions = _map([("coast", (0.2, 0.5)), ("mountains", (0.5, 0.5)), ("coast", (0.5, 0.25)),
                       ("swamp", (0.75, 0.6)), ("plains", (0.6, 0.75))])  # fmt: skip
    for rid in ("r0", "r2"):  # a coast is not all grassland: lagoons, bays or an inner sea
        c, n = _share(m, rid)
        assert c["plains"] + c["forest"] < n * 0.95
    peaks, n = _share(m, "r1")
    assert peaks["mountains"] >= n * 0.4
    swamp, _ = _share(m, "r3")
    assert swamp["mountains"] == 0


def test_isles_hold_no_towns():
    regions = [hm.MapRegion(id="r0", biome="coast", location="west", spot=(0.25, 0.5)),
               hm.MapRegion(id="r1", biome="plains", location="east", spot=(0.7, 0.5))]  # fmt: skip
    feats = [hm.MapFeature(id=f"t{i}", region_id="r0", kind="village", is_settlement=True) for i in range(6)]
    m = hm.generate_map(regions, feats, size="medium", seed=3)
    for spot in m.positions.values():
        assert m.terrain[spot] not in hm.ANY_WATER
        # every town touches land it can be walked to
        assert any(m.terrain[n] not in hm.WATER for n in hm.neighbors(*spot, m.cols, m.rows))


def test_leaders_named_alike_get_new_names_and_their_words_follow():
    factions = [
        {"leader_name": "Varerius Aurius", "description": "Led by Varerius Aurius."},
        {"leader_name": "High Justiciar Valerius Sol", "description": "Valerius Sol keeps the law."},
        {"leader_name": "Kaelen Voss", "description": ""},
        {"leader_name": "High Overlord Kaelen Vane", "description": "Kaelen Vane rules."},
    ]
    renamed = nm.distinct_leaders(factions, [{"sample_names": ["Thorvak", "Brenna", "Ulrika", "Dagmar"]}], random.Random(1))
    assert len(renamed) == 2
    firsts = [nm._word(f["leader_name"]) for f in factions]
    assert len({w[:3] for w in firsts}) == 4
    assert factions[1]["leader_name"].startswith("High Justiciar ")
    assert factions[1]["leader_name"].removeprefix("High Justiciar ") in factions[1]["description"]


def test_townsfolk_names_open_unlike_people_already_there():
    made = nm.Namer(["Kaelo", "Kaene", "Bram", "Tilda"]).make(random.Random(2), 3, openings={"kae"}, family=False)
    assert all(not n.lower().startswith("kae") for n in made)


def test_bigger_worlds_ask_for_more_gods():
    small = prompts.overview_task(WorldSettings(prompt="A world of gods", world_size="small"))
    epic = prompts.overview_task(WorldSettings(prompt="A world of gods", world_size="epic"))
    assert "about 4" in small and "about 10" in epic
