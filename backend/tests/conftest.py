import os

# The world clock's background ticker stays off in tests; they move clocks themselves.
os.environ.setdefault("TTRPG_CLOCK_TICK", "0")
# Journeys take real seconds in play; tests arrive at once unless they set this themselves.
os.environ.setdefault("TTRPG_TRAVEL_SECS", "0")

import pytest


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own data folder; nothing touches the real one."""
    monkeypatch.setenv("TTRPG_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("TTRPG_FAKE_LLM", raising=False)
    yield tmp_path / "data"
    # Let go of the test's database files, so its folder can be cleaned up (on Windows
    # an open file can't be deleted) and the next test starts from nothing.
    from app.storage import sqlite_files

    sqlite_files.release_all()


@pytest.fixture(autouse=True)
def adventure_scope():
    """Tests that read the world straight from its store set ADVENTURE to the hero they
    play (as the server does per request); this puts it back afterwards."""
    from app.storage.world_store import ADVENTURE, HERO

    token = ADVENTURE.set("")
    hero = HERO.set("")
    yield
    ADVENTURE.reset(token)
    HERO.reset(hero)


def as_hero(hero_id: str) -> None:
    """Read and write the store as this hero's adventure, like a request from their player."""
    from app.storage.world_store import ADVENTURE

    ADVENTURE.set(hero_id)


@pytest.fixture(autouse=True)
def no_rulebook():
    """A free rein world's rulebook never leaks from one test into the next."""
    from app.rules import rulebook

    rulebook.activate(None)
    yield
    rulebook.activate(None)
