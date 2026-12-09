from app.worldgen.hexmap import MapFeature, MapRegion, generate_map, hex_distance, neighbors

REGIONS = [
    MapRegion("r:forest", "forest", "northwest"),
    MapRegion("r:peaks", "mountains", "north"),
    MapRegion("r:vale", "plains", "center"),
    MapRegion("r:mire", "swamp", "southwest"),
    MapRegion("r:sands", "desert", "east"),
    MapRegion("r:shore", "coast", "south"),
]
FEATURES = [MapFeature(f"settlement:{i}", REGIONS[i % 6].id, "town", True) for i in range(10)] + [
    MapFeature(f"poi:{i}", REGIONS[i % 6].id, "cave", False) for i in range(8)
]


def test_map_is_deterministic_for_a_seed():
    a = generate_map(REGIONS, FEATURES, size="medium", seed=11)
    b = generate_map(REGIONS, FEATURES, size="medium", seed=11)
    c = generate_map(REGIONS, FEATURES, size="medium", seed=12)
    assert a.terrain == b.terrain and a.positions == b.positions
    assert a.terrain != c.terrain


def test_every_feature_is_on_its_own_land_hex():
    m = generate_map(REGIONS, FEATURES, size="medium", seed=5)
    spots = list(m.positions.values())
    assert len(spots) == len(set(spots)) == len(FEATURES)
    for feat in FEATURES:
        spot = m.positions[feat.id]
        assert m.terrain[spot] not in ("ocean", "shallows")
        if feat.is_settlement:
            assert m.terrain[spot] not in ("mountains", "swamp", "jungle")


def test_every_region_has_land_and_features_prefer_their_region():
    m = generate_map(REGIONS, FEATURES, size="medium", seed=5)
    owned = set(m.region.values()) - {None}
    assert owned == {r.id for r in REGIONS}
    in_own_region = sum(m.region[m.positions[f.id]] == f.region_id for f in FEATURES)
    assert in_own_region >= len(FEATURES) * 0.8


def test_roads_are_connected_paths_between_settlements():
    m = generate_map(REGIONS, FEATURES, size="small", seed=3)
    assert m.roads
    for road in m.roads:
        path = [tuple(p) for p in road["path"]]
        assert path[0] == m.positions[road["from_id"]]
        assert path[-1] == m.positions[road["to_id"]]
        for a, b in zip(path, path[1:]):
            assert hex_distance(a, b) == 1
            assert b in neighbors(*a, m.cols, m.rows)


def test_single_region_world_works():
    m = generate_map([MapRegion("r:only", "plains", "center")], [MapFeature("settlement:a", "r:only", "village", True)], size="small", seed=1)
    assert "settlement:a" in m.positions


def test_rivers_and_lakes():
    from collections import Counter

    from app.worldgen.hexmap import ANY_WATER, MapFeature, MapRegion, generate_map, neighbors

    regs = [
        MapRegion(f"r{i}", b, loc)
        for i, (b, loc) in enumerate(
            [("mountains", "north"), ("forest", "west"), ("plains", "center"), ("swamp", "south"), ("hills", "east")]
        )
    ]
    feats = [MapFeature(f"t{i}", f"r{i % 5}", "town", True) for i in range(8)] + [
        MapFeature(f"p{i}", f"r{i % 5}", "ruin", False) for i in range(6)
    ]
    rivers = lakes = 0
    for seed in range(1, 7):
        m = generate_map(regs, feats, size="large", seed=seed)
        c = Counter(m.terrain.values())
        rivers += c["river"]
        lakes += c["lake"]
        # Nothing is built in the water, and every town is still reachable by road.
        assert all(m.terrain[h] not in ANY_WATER for h in m.positions.values())
        assert len(m.roads) == 7
        # A river is never more than one hex wide along its run: each river hex touches at
        # most two others (where it came from and where it goes), or three where two meet.
        for h, t in m.terrain.items():
            if t == "river":
                assert sum(m.terrain[n] == "river" for n in neighbors(*h, m.cols, m.rows)) <= 3
    assert rivers > 30 and lakes > 10
