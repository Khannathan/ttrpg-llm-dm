"""Keeps exactly one of our model profiles loaded in LM Studio at a time.

An RX 6600 has 8 GB of VRAM: Gemma 26B A4B (world building) and Gemma 12B (DM) can't
both sit in it, so before each task we make sure the right model is loaded and the other
one is unloaded. Model keys are matched loosely so "gemma-4-12b" finds
"google/gemma-4-12b-it-qat" and similar.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from app.config import ModelProfile
from app.llm.client import LLMError, LMStudioClient, ModelManagementUnsupported

log = logging.getLogger(__name__)


class ModelNotFound(LLMError):
    """The configured model isn't downloaded in LM Studio."""


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def resolve_model_key(wanted: str, available: list[str]) -> str | None:
    """Pick the available model that best matches ``wanted``.

    Exact match wins, then a match ignoring case/punctuation, then the shortest key that
    contains the wanted name (or its last path segment).
    """
    if wanted in available:
        return wanted
    w = _norm(wanted)
    tail = _norm(wanted.split("/")[-1])
    for key in available:
        if _norm(key) == w:
            return key
    candidates = [k for k in available if w in _norm(k) or (tail and tail in _norm(k))]
    if candidates:
        return min(candidates, key=len)
    return None


class ModelManager:
    def __init__(self, client: LMStudioClient, manage: bool = True, keep_others: bool = False):
        self.client = client
        self.manage = manage
        # Two machines: each model has its own hardware, so loading one never unloads the other.
        self.keep_others = keep_others
        self._lock = asyncio.Lock()
        self._supported: bool | None = None

    async def ensure_loaded(self, profile: ModelProfile) -> str:
        """Load ``profile.model`` (unloading other LLMs) and return the id to chat with."""
        if not self.manage or self._supported is False:
            return profile.model
        async with self._lock:
            try:
                models = await self.client.list_models()
            except ModelManagementUnsupported:
                log.warning("LM Studio can't load/unload over REST; leaving models to it (JIT).")
                self._supported = False
                return profile.model
            self._supported = True
            llms = [m for m in models if m.get("type", "llm") in ("llm", "vlm")]
            key = resolve_model_key(profile.model, [m["key"] for m in llms])
            if key is None:
                names = ", ".join(m["key"] for m in llms) or "none"
                raise ModelNotFound(
                    f"Model '{profile.model}' isn't downloaded in LM Studio. Available: {names}"
                )
            target: dict[str, Any] = next(m for m in llms if m["key"] == key)
            # Free VRAM first: unload every other loaded LLM.
            for m in llms:
                if m["key"] == key or self.keep_others:
                    continue
                for inst in m.get("loaded_instances") or []:
                    await self.client.unload_model(inst["id"])
            loaded = target.get("loaded_instances") or []
            if loaded:
                return str(loaded[0]["id"])
            return await self.client.load_model(key, profile.context_length)

