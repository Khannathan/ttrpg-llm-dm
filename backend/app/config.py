"""App settings, stored as JSON in the data folder so the UI can edit them."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Where worlds and settings live. Override with TTRPG_DATA_DIR."""
    path = Path(os.environ.get("TTRPG_DATA_DIR", REPO_ROOT / "data"))
    path.mkdir(parents=True, exist_ok=True)
    return path


Thinking = Literal["model", "off", "low", "medium", "high", "on", "auto"]
JOBS = ("worldgen", "drafts", "names", "art", "play")
# 2: world creation's thinking defaults to "off" (saved "model" becomes "off" once).
SETTINGS_VERSION = 2


class ModelProfile(BaseModel):
    """One LM Studio model and how to call it."""

    model: str = Field(description="LM Studio model key, e.g. google/gemma-4-26b-a4b")
    context_length: int = Field(8192, ge=1024, le=262144)
    temperature: float = Field(0.8, ge=0.0, le=2.0)
    max_tokens: int = Field(2048, ge=64, le=32768)
    # Thinking before answering. "off" is fastest and, measured on Gemma 4, saves most of
    # the tokens; "auto" leaves it to LM Studio. Other levels need a model that has them.
    reasoning: Literal["off", "low", "medium", "high", "on", "auto"] = "off"


class LLMSettings(BaseModel):
    base_url: str = "http://localhost:1234"
    api_token: str | None = Field(
        None, description="Only needed if LM Studio auth is turned on"
    )
    # With 8 GB of VRAM only one model fits, so the app unloads the other model before
    # loading the one a task needs. Turn off to let LM Studio manage loading itself.
    manage_models: bool = True
    # Two machines (LM Studio's LM Link, or two GPUs): the world model and the DM model each
    # have their own hardware, so neither is ever unloaded for the other and both answer at
    # the same time. World building, the editor, pictures, new towns' people and the
    # campaign journal then go to the world model while the DM keeps playing.
    two_machines: bool = False
    request_timeout_s: float = Field(900.0, ge=10)
    max_retries: int = Field(3, ge=1, le=10)
    worldgen: ModelProfile = ModelProfile(
        model="google/gemma-4-26b-a4b",
        context_length=8192,
        temperature=0.9,
        max_tokens=4096,
    )
    dm: ModelProfile = ModelProfile(
        model="google/gemma-4-12b",
        context_length=8192,
        temperature=0.8,
        max_tokens=1536,
    )
    # How many requests to send LM Studio at once (its "Max Concurrent Predictions", 4 by
    # default, must be at least this). Separate adventures then get answers side by side.
    parallel: int = Field(1, ge=1, le=4)
    # Use the built-in fake model instead of LM Studio (for tests and offline demos).
    fake: bool = False
    # Thinking per job, over the model's own ``reasoning``: "model" keeps the model's
    # setting. Jobs: worldgen (world creation), drafts (classes, abilities, subclasses),
    # names (grind spots, materials), art (card and foe pictures), play (everything live).
    # World creation thinks "off" by default: in a real Epic build, thinking was 81% of what
    # Gemma 4 wrote and most of the 7 hours it took (thinking on still works, with room for it).
    thinking: dict[str, Thinking] = Field(
        default_factory=lambda: {"worldgen": "off", "drafts": "model", "names": "off", "art": "off", "play": "model"}
    )
    # Which model draws the ASCII art in the background, or "off" (library pictures only).
    # "worldgen" is the better artist, but on one 8 GB GPU it swaps models with the DM, so
    # it only draws once play has been quiet for a while.
    art_model: Literal["worldgen", "dm", "off"] = "worldgen"
    # Bumped when a default changes in a way saved settings should pick up once (see _migrate).
    settings_version: int = SETTINGS_VERSION


class ServerSettings(BaseModel):
    """Playing with friends over Tailscale."""

    max_players: int = Field(4, ge=1, le=16, description="Players online at once, the host included")
    # Experimental: no limit on players online. The single GPU gets slower with each one.
    lift_cap: bool = False
    # A request from this PC itself is the host, with no password.
    local_is_host: bool = True
    # Only this PC and Tailscale addresses may connect. Turn on to allow your home network too.
    allow_lan: bool = False
    invite_days: int = Field(7, ge=1, le=90)
    # In a party, how long the DM waits for everyone's actions before answering them together.
    action_window_s: int = Field(45, ge=5, le=300)
    # In a fight with friends, how long each player has for their turn before the game plays it.
    turn_timer_s: int = Field(60, ge=10, le=600)


class AppSettings(BaseModel):
    llm: LLMSettings = LLMSettings()
    server: ServerSettings = ServerSettings()


def _migrate(raw: dict) -> dict:
    """Saved settings from before a default changed, brought up to date once."""
    llm = raw.get("llm")
    if not isinstance(llm, dict):
        return raw
    if int(llm.get("settings_version") or 1) < 2:
        thinking = llm.get("thinking")
        if isinstance(thinking, dict) and thinking.get("worldgen", "model") == "model":
            thinking["worldgen"] = "off"
    llm["settings_version"] = SETTINGS_VERSION
    return raw


class SettingsStore:
    """Loads and saves settings.json; env TTRPG_FAKE_LLM=1 forces the fake model."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "settings.json"
        self._lock = threading.Lock()
        self._settings = self._load()

    def _load(self) -> AppSettings:
        settings = AppSettings()
        if self.path.exists():
            settings = AppSettings.model_validate(
                _migrate(json.loads(self.path.read_text("utf-8")))
            )
        if os.environ.get("TTRPG_FAKE_LLM") == "1":
            settings.llm.fake = True
        return settings

    def get(self) -> AppSettings:
        return self._settings.model_copy(deep=True)

    def save(self, settings: AppSettings) -> AppSettings:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(settings.model_dump_json(indent=2), "utf-8")
            self._settings = settings
        return self.get()
