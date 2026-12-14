"""What the game has learned about each model's thinking, kept between runs.

Some models think before every answer whatever they are asked (Qwen3.5 in LM Studio
refuses any reasoning setting). A reply budget sized for the answer alone is then spent
entirely on thinking: in a real run every DM turn was cut off twice before a third try,
with four times the room, finally answered. So each reply's thinking is measured here, and
a model known to think gets room for it from the first try.

Kept in ``data/logs/model-habits.json``: {model key: {"thinks": tokens, "refuses": bool}}.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from app.config import data_dir

log = logging.getLogger(__name__)

# A reply counts as thinking when at least this many of its tokens were thinking.
MIN_THINKING = 64
# Room kept for thinking: this much more than the most a model has been seen to think.
HEADROOM = 1.25


def thinking_tokens(reply: Any) -> int:
    """How many tokens of ``reply`` were thinking (from LM Studio's counts, else guessed)."""
    usage = getattr(reply, "usage", None) or {}
    n = usage.get("reasoning_output_tokens")
    if n is None:
        n = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    if n is None:
        n = len(getattr(reply, "reasoning", "") or "") // 4
    return int(n or 0)


class ModelHabits:
    def __init__(self, path: Path | None = None):
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] | None = None

    @property
    def path(self) -> Path:
        return self._path or data_dir() / "logs" / "model-habits.json"

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._data is None:
            try:
                self._data = json.loads(self.path.read_text("utf-8"))
            except (OSError, ValueError):
                self._data = {}
        return self._data

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=1), "utf-8")
        except OSError as exc:  # never break a game over a note
            log.warning("Couldn't save model habits: %s", exc)

    def get(self, model: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._load().get(model, {}))

    def all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._load().items()}

    def thinks(self, model: str) -> int:
        """Tokens of room this model needs for thinking it can't be stopped from doing."""
        return int(self.get(model).get("thinks", 0))

    def refuses(self, model: str) -> bool:
        return bool(self.get(model).get("refuses"))

    def note_refused(self, model: str) -> None:
        with self._lock:
            entry = self._load().setdefault(model, {})
            if not entry.get("refuses"):
                entry["refuses"] = True
                self._save()

    def note_reply(self, model: str, reply: Any) -> None:
        """Remember how much an uncontrolled model thought. A reply cut off while thinking
        only shows the least it needs, so it counts half again."""
        n = thinking_tokens(reply)
        if n < MIN_THINKING:
            return
        if getattr(reply, "finish_reason", None) == "length" and not (getattr(reply, "content", "") or "").strip():
            n = int(n * 1.5)
        with self._lock:
            entry = self._load().setdefault(model, {})
            # Lean towards the latest replies, but never shrink below what a recent one needed.
            old = int(entry.get("thinks", 0))
            new = max(n, int(old * 0.8)) if old else n
            if new != old:
                entry["thinks"] = new
                self._save()


HABITS = ModelHabits()
