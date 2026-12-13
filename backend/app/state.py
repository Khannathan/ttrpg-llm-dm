"""Process-wide services, created once when the app starts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.accounts import AccountStore
from app.config import SettingsStore, data_dir
from app.events import EventHub
from app.jobs import JobManager
from app.llm import make_llm_service
from app.storage.world_store import WorldRegistry


@dataclass
class AppState:
    settings: SettingsStore
    worlds: WorldRegistry
    jobs: JobManager
    llm: Any
    accounts: AccountStore
    events: EventHub
    # world id -> when someone last asked anything about it (the clock runs while it's visited)
    visits: dict[str, float] = field(default_factory=dict)
    vesper_positions: dict[tuple[str, str, bool, str], tuple[int, int, float]] = field(default_factory=dict)
    ticker: Any = None
    artist: Any = None  # draws card and foe pictures in the background (app/art/draw.py)

    @classmethod
    def create(cls) -> "AppState":
        settings = SettingsStore()
        return cls(
            settings=settings,
            worlds=WorldRegistry(data_dir() / "worlds"),
            jobs=JobManager(),
            llm=make_llm_service(settings.get().llm),
            accounts=AccountStore(data_dir() / "accounts.db"),
            events=EventHub(),
        )

    async def reload_llm(self) -> None:
        """Rebuild the LLM service after settings change."""
        old = self.llm
        self.llm = make_llm_service(self.settings.get().llm)
        await old.aclose()
