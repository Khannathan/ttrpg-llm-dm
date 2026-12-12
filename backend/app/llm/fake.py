"""A stand-in model that invents schema-shaped data without LM Studio.

Used by the tests and by ``TTRPG_FAKE_LLM=1`` for offline demos. It fills any schema
with random but well-formed values, including references that don't match anything, so
the world pipeline's cross-reference repair gets exercised too.
"""

from __future__ import annotations

import asyncio
import os
import random
from typing import Any, TypeVar

from pydantic import BaseModel

from app.llm.activity import TRACKER
from app.llm.structured import STREAM_SINK, Role, job_of, llm_schema

T = TypeVar("T", bound=BaseModel)

_SYL_A = ["ka", "or", "vel", "thra", "mi", "dun", "sa", "bel", "gor", "ny", "es", "tor", "lu", "ar", "fen"]
_SYL_B = ["en", "is", "ar", "oth", "ia", "um", "ek", "wyn", "dor", "mar", "eth", "ul", "ra", "on"]
_WORDS = (
    "ancient storm forgotten crown river ember shadow oath silver ruin wild harvest iron "
    "pact whisper moon tide ash hollow spire bloom"
).split()

# Flags the fake DM should raise only sometimes, so offline play isn't a fight every turn.
_FLAG_ODDS = {"start_combat": 0.15, "needs_check": 0.4}

# Lists the fake DM should usually leave empty (most scenes hand out nothing).
_SPARSE_LISTS = {"items_found": 0.15, "loot": 0.6, "reputation": 0.35, "new_people": 0.3, "quest_updates": 0.3}

# Optional objects the fake DM should usually leave out.
_SPARSE_OPTIONALS = {"quest_offer": 0.2}

# Fields filled without touching the random stream, so adding them doesn't reshuffle every
# fake world the tests rely on. "" lets the role's default pool name show.
# Lists whose schema got shorter: drawn at the old size so fake worlds stay the same.
_DRAW_MAX = {"features": 4}

_FIXED = {"resource_name": "", "roller": "", "sample_names": ["Aldric Venn", "Brenna", "Corvo", "Isolde Marr"]}

_NAME_HINTS = ("name", "giver", "leader", "race", "region", "settlement", "faction", "home", "rival", "ruling")


class FakeLLMService:
    def __init__(self, seed: int = 7, delay: float | None = None):
        self.rng = random.Random(seed)
        self.calls: list[str] = []
        # TTRPG_FAKE_DELAY=2 makes each call take 2 seconds, to watch progress in the UI.
        self.delay = float(os.environ.get("TTRPG_FAKE_DELAY", "0")) if delay is None else delay

    async def aclose(self) -> None:
        return None

    async def warm(self, role: Role) -> str:
        with TRACKER.request(role, "stand-in", job_of(role)) as act:
            act.what = f"Loading the {'world' if role == 'worldgen' else 'DM'} model"
            act.start()
            if self.delay:
                await asyncio.sleep(self.delay)
        return "ready"

    async def generate_text(self, role: Role, messages: list[dict[str, str]], *, temperature: float | None = None) -> str:
        self.calls.append("text")
        with TRACKER.request(role, "stand-in", job_of(role)) as act:
            act.start()
            if self.delay:
                await asyncio.sleep(self.delay)
        return " ".join(self.rng.choice(_WORDS) for _ in range(24)).capitalize() + "."

    async def generate_json(
        self, role: Role, schema: type[T], messages: list[dict[str, str]], *, temperature: float | None = None
    ) -> T:
        self.calls.append(schema.__name__)
        with TRACKER.request(role, "stand-in", job_of(role), schema.__name__) as act:
            act.start()
            return await self._json(schema)

    async def _json(self, schema: type[T]) -> T:
        data = self._fill(llm_schema(schema), "root")
        sink = STREAM_SINK.get()
        if self.delay and sink and isinstance(data.get("narration"), str):
            # Write the narration out word by word, like a streaming model.
            words = data["narration"].split()
            for i in range(1, len(words) + 1):
                sink(" ".join(words[:i]))
                await asyncio.sleep(self.delay / max(1, len(words)))
        elif self.delay:
            await asyncio.sleep(self.delay)
        return schema.model_validate(data)

    # ---- random filling ---------------------------------------------------

    def _name(self) -> str:
        parts = [self.rng.choice(_SYL_A)] + [self.rng.choice(_SYL_B) for _ in range(self.rng.randint(1, 2))]
        return "".join(parts).capitalize()

    def _sentence(self, n: int = 12) -> str:
        return " ".join(self.rng.choice(_WORDS) for _ in range(n)).capitalize() + "."

    def _fill(self, node: dict[str, Any], key: str) -> Any:
        if key in _FIXED:
            return _FIXED[key]
        if "anyOf" in node:
            if key in _SPARSE_OPTIONALS and self.rng.random() > _SPARSE_OPTIONALS[key]:
                return None
            options = [o for o in node["anyOf"] if o.get("type") != "null"] or node["anyOf"]
            return self._fill(options[0], key)
        if "enum" in node:
            return self.rng.choice(node["enum"])
        kind = node.get("type")
        if kind == "object":
            return {k: self._fill(v, k) for k, v in node.get("properties", {}).items()}
        if kind == "array":
            if key in _SPARSE_LISTS and self.rng.random() > _SPARSE_LISTS[key]:
                return []
            lo = node.get("minItems", 1)
            hi = node.get("maxItems", lo + 2)
            most = hi
            hi = _DRAW_MAX.get(key, hi)  # draw as before, then keep what the schema allows
            out = [self._fill(node["items"], key) for _ in range(self.rng.randint(lo, max(lo, min(hi, lo + 3))))]
            return out[:most]
        if kind == "integer":
            return self.rng.randint(node.get("minimum", 0), node.get("maximum", 10))
        if kind == "number":
            return round(self.rng.uniform(node.get("minimum", 0), node.get("maximum", 1)), 2)
        if kind == "boolean":
            return self.rng.random() < _FLAG_ODDS.get(key, 0.5)
        if key == "narration":
            return " ".join(self._sentence(self.rng.randint(10, 18)) for _ in range(4))
        if any(h in key for h in _NAME_HINTS) or key == "title":
            return self._name()
        return self._sentence()
