"""ASCII art: the frame checker, the hand-made library, the gallery and queue, the worker,
and the per-job thinking setting."""

import asyncio
import time

import pytest

from app.art import draw, frame, gallery, library
from app.config import LLMSettings
from app.llm.structured import LMStudioService, job
from tests.test_play import game  # noqa: F401  (fixture)


class Book:
    """A stand-in world store: just world meta."""

    def __init__(self):
        self.meta = {}

    def get_world_meta(self, key, default=None):
        return self.meta.get(key, default)

    def set_world_meta(self, key, value):
        self.meta[key] = value


# ---- the frame -------------------------------------------------------------------------


def test_every_library_picture_fits_its_frame():
    for key, pic in library.PICTURES.items():
        kind = "boss" if key in ("dragon", "giant") else "card"
        w, h = frame.size_for(kind)
        rows = frame.clean(pic, w, h)
        assert rows, key
        assert len(rows) == h and all(len(r) == w for r in rows)


def test_clean_centres_trims_and_strips_fences():
    raw = "```\n\n   /\\\n  /  \\\n /____\\\n\n```"
    rows = frame.clean(raw, 20, 8)
    assert rows and len(rows) == 8 and all(len(r) == 20 for r in rows)
    drawn = [r for r in rows if r.strip()]
    assert [r.strip() for r in drawn] == ["/\\", "/  \\", "/____\\"]


def test_clean_rejects_what_is_not_a_picture():
    assert frame.clean("A fierce wolf with grey fur snarls at the heroes in the dark woods", 20, 8) is None
    assert frame.clean("", 20, 8) is None
    assert frame.clean(["#" * 20] * 8, 20, 8) is None  # a solid block
    assert frame.clean(["/" + " " * 40 + "\\"] * 4, 20, 8) is None  # far too wide to crop
    assert frame.clean([f"row {i}" for i in range(20)], 20, 8) is None  # far too tall


def test_clean_keeps_plain_ascii_only():
    rows = frame.clean(["  ★/\\★", " /  \\", "/____\\"], 20, 8)
    assert rows and all(ord(ch) < 127 for r in rows for ch in r)


def test_library_picks_by_the_subjects_words():
    assert library.pick("Ash Wolf", "snapping jaws", "foe") == "wolf"
    assert library.pick("Searing Burst", "fire damage", "card") == "flame"
    assert library.pick("Old Cinderwyrm", "a dragon", "boss") == "dragon"
    assert library.pick("Zzyx", "", "boss") == "giant"
    assert library.pick("Zzyx", "", "foe") == library.pick("Zzyx", "", "foe")  # stable


# ---- the gallery -------------------------------------------------------------------------


def test_one_picture_per_card_design_queued_until_drawn():
    book = Book()
    a = {"key": "weapon:versatile:strike", "name": "Longsword: Strike", "text": "Deal 6 damage."}
    b = {"key": "weapon:versatile:strike", "name": "Longsword: Strike", "text": "Deal 6 damage."}
    gallery.dress_cards(book, [a, b])
    assert a["art"] is None and len(gallery.queued(book)) == 1
    gallery.dress_cards(book, [a])
    assert len(gallery.queued(book)) == 1  # not queued twice
    subject = gallery.queued(book)[0]
    gallery.put(book, subject["key"], library.draw(subject["name"], subject["text"]), "library")
    gallery.dress_cards(book, [a, b])
    assert a["art"] and a["art"] == b["art"] and not gallery.queued(book)


def test_foes_share_a_picture_by_name_and_bosses_get_a_bigger_one():
    book = Book()
    foes = [{"name": "Bandit 1", "threat": "standard"}, {"name": "Bandit 2", "threat": "standard"},
            {"name": "Toroth", "threat": "boss"}]  # fmt: skip
    gallery.dress_foes(book, foes)
    keys = [q["key"] for q in gallery.queued(book)]
    assert keys == ["foe:bandit", "boss:toroth"]
    assert gallery.queued(book)[1]["kind"] == "boss"


# ---- drawing -------------------------------------------------------------------------------


class Artist:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    async def generate_json(self, role, schema, messages, *, temperature=None):
        self.calls += 1
        return schema(rows=self.rows)


def test_a_good_drawing_is_kept_and_a_bad_one_falls_back_to_the_library():
    subject = {"key": "card:x", "name": "Strike", "text": "", "kind": "card"}
    good = Artist(["   /\\", "  /  \\", " /____\\", "   ||"])
    rows, by = asyncio.run(draw.draw_one(good, "worldgen", subject))
    assert by == "ai" and len(rows) == 8 and good.calls == 1
    bad = Artist(["This is a sentence about a sword and a hero."])
    rows, by = asyncio.run(draw.draw_one(bad, "worldgen", subject))
    assert by == "library" and bad.calls == draw.TRIES and len(rows) == 8


class FakeApp:
    def __init__(self, store, llm, art_model="worldgen"):
        from types import SimpleNamespace

        self.visits = {"w": time.time()}
        self.llm = llm
        self.worlds = SimpleNamespace(exists=lambda w: True, open=lambda w: store)
        self.events = SimpleNamespace(publish=lambda *a, **k: None)
        s = LLMSettings(art_model=art_model)
        self.settings = SimpleNamespace(get=lambda: SimpleNamespace(llm=s))


def test_the_worker_waits_for_the_model_to_be_quiet():
    book = Book()
    gallery.want(book, [{"key": "foe:wolf", "name": "Wolf", "text": "", "kind": "foe"}])
    llm = Artist(["  /\\_/\\", " ( o.o )", "  > ^ <"])
    llm.last_used = time.time()  # the DM just answered
    worker = draw.ArtWorker(FakeApp(book, llm))
    assert asyncio.run(worker.tick()) == 0 and llm.calls == 0
    llm.last_used = time.time() - draw.QUIET_S - 1
    assert asyncio.run(worker.tick()) == 1
    assert gallery.get(book, "foe:wolf")["by"] == "ai" and not gallery.queued(book)


def test_with_drawing_off_the_library_fills_the_queue():
    book = Book()
    gallery.want(book, [{"key": "foe:wolf", "name": "Wolf", "text": "", "kind": "foe"}])
    llm = Artist([])
    worker = draw.ArtWorker(FakeApp(book, llm, art_model="off"))
    assert asyncio.run(worker.tick()) == 1 and llm.calls == 0
    assert gallery.get(book, "foe:wolf")["by"] == "library"


# ---- thinking per job ------------------------------------------------------------------


def test_each_job_can_think_differently():
    s = LLMSettings()
    s.worldgen.reasoning = "off"
    s.thinking = {**s.thinking, "art": "low", "worldgen": "model", "drafts": "medium"}
    svc = LMStudioService(s)
    assert svc.profile("worldgen").reasoning == "off"  # world creation keeps the model's
    with job("art"):
        assert svc.profile("worldgen").reasoning == "low"
    with job("drafts"):
        assert svc.profile("dm").reasoning == "medium"
    assert svc.profile("dm").reasoning == s.dm.reasoning  # live play: the model's own
    asyncio.run(svc.aclose())


def test_old_settings_files_get_the_new_fields():
    s = LLMSettings.model_validate({"base_url": "http://localhost:1234"})
    assert s.thinking["art"] == "off" and s.thinking["play"] == "model" and s.art_model == "worldgen"


# ---- in play ---------------------------------------------------------------------------------


def test_a_card_fight_shows_pictures_or_waits_for_them(game):
    from tests.test_card_play import _cards_world, _fight

    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    state = _fight(client, wid, dm)
    foes = [f for f in state["combat"]["fighters"] if f["side"] == "foe"]
    me = next(f for f in state["combat"]["fighters"] if f["id"] == state["combat"]["me"])
    assert all("art" in f for f in foes) and all("art" in c for c in me["hand"])
    store = client.app.state.app.worlds.open(wid)
    queued = {q["key"] for q in gallery.queued(store)}
    assert "foe:bandit" in queued
    gallery.put(store, "foe:bandit", library.draw("Bandit", "", "foe"), "library")
    state = client.get(f"/api/worlds/{wid}/play").json()
    foes = [f for f in state["combat"]["fighters"] if f["side"] == "foe"]
    assert all(f["art"] and len(f["art"]) == 8 for f in foes)


@pytest.mark.parametrize("n", [3])
def test_the_art_bench_keeps_the_better_setting(game, n):
    client, *_ = game
    r = client.post(f"/api/llm/bench/art?n={n}")
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["thinking"] for x in out["results"]] == ["off", "low"]
    assert all(x["passed"] + x["failed"] == n for x in out["results"])
    assert client.get("/api/settings").json()["llm"]["thinking"]["art"] == out["chosen"]


def test_with_two_machines_the_world_model_draws_while_the_dm_plays():
    book = Book()
    gallery.want(book, [{"key": "foe:wolf", "name": "Wolf", "text": "", "kind": "foe"}])
    llm = Artist(["  /\\_/\\", " ( o.o )", "  > ^ <"])
    llm.two_machines = True
    llm.last_used = time.time()  # the DM just answered: no matter, it's another machine
    llm.last_used_by = {"dm": time.time()}
    assert asyncio.run(draw.ArtWorker(FakeApp(book, llm)).tick()) == 1


def test_with_two_machines_drawing_still_gives_way_to_world_building():
    book = Book()
    gallery.want(book, [{"key": "foe:wolf", "name": "Wolf", "text": "", "kind": "foe"}])
    llm = Artist(["  /\\_/\\", " ( o.o )", "  > ^ <"])
    llm.two_machines = True
    llm.last_used_by = {"worldgen": time.time()}  # a world is being made
    assert asyncio.run(draw.ArtWorker(FakeApp(book, llm)).tick()) == 0 and llm.calls == 0
