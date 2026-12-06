"""Structured (JSON) generation with validation and retry.

Small local models drift from the format now and then. Every structured request:
1. sends the Pydantic model's JSON schema as LM Studio's ``response_format`` (grammar-
   constrained decoding, so the reply is usually valid on the first try);
2. pulls the JSON out of the reply even if the model wrapped it in prose or fences;
3. validates it with Pydantic (which also clamps numbers into legal ranges);
4. on failure, shows the model its own reply plus the error and asks again.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import LLMSettings, ModelProfile
from app.llm.client import LLMError, LMStudioClient
from app.llm.models import ModelManager

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
Role = Literal["worldgen", "dm"]


class StructuredOutputError(LLMError):
    """The model never produced JSON that matched the schema."""


def llm_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for ``model`` with every ``$ref`` inlined.

    llama.cpp's grammar converter (used by LM Studio) handles plain nested schemas most
    reliably, so we expand ``$defs`` and drop ``title`` noise.
    """
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def expand(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                merged = {**copy.deepcopy(defs[name]), **{k: v for k, v in node.items() if k != "$ref"}}
                return expand(merged)
            out = {}
            for k, v in node.items():
                if k == "properties":  # keys here are field names, not schema keywords
                    out[k] = {name: expand(sub) for name, sub in v.items()}
                elif k not in ("title", "default"):
                    out[k] = expand(v)
            return out
        if isinstance(node, list):
            return [expand(v) for v in node]
        return node

    schema = expand(raw)
    _require_all(schema)
    return schema


def _require_all(node: Any) -> None:
    """Mark every object property required and forbid extras (strict structured output)."""
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            node["required"] = list(node["properties"].keys())
            node["additionalProperties"] = False
        for v in node.values():
            _require_all(v)
    elif isinstance(node, list):
        for v in node:
            _require_all(v)


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and chatter around it."""
    text = text.strip()
    # Some models emit a thinking block before the answer.
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for block in _FENCE.findall(text):
        try:
            return json.loads(block.strip())
        except json.JSONDecodeError:
            continue
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise json.JSONDecodeError("No JSON object found", text, 0)
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = []
        for err in exc.errors()[:8]:
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            parts.append(f"- {loc}: {err['msg']}")
        return "\n".join(parts)
    return str(exc)[:400]


class LLMService(Protocol):
    async def generate_json(
        self, role: Role, schema: type[T], messages: list[dict[str, str]], *, temperature: float | None = None
    ) -> T: ...

    async def generate_text(
        self, role: Role, messages: list[dict[str, str]], *, temperature: float | None = None
    ) -> str: ...


class LMStudioService:
    """The real service: model swapping + structured output over LM Studio."""

    def __init__(self, settings: LLMSettings, client: LMStudioClient | None = None):
        self.settings = settings
        self.client = client or LMStudioClient(settings)
        self.models = ModelManager(self.client, manage=settings.manage_models)
        # One GPU: run one generation at a time.
        self._gpu = asyncio.Lock()

    def profile(self, role: Role) -> ModelProfile:
        return self.settings.worldgen if role == "worldgen" else self.settings.dm

    async def aclose(self) -> None:
        await self.client.aclose()

    async def generate_text(
        self, role: Role, messages: list[dict[str, str]], *, temperature: float | None = None
    ) -> str:
        profile = self.profile(role)
        async with self._gpu:
            model_id = await self.models.ensure_loaded(profile)
            return await self.client.chat(
                model=model_id,
                messages=messages,
                temperature=profile.temperature if temperature is None else temperature,
                max_tokens=profile.max_tokens,
            )

    async def generate_json(
        self, role: Role, schema: type[T], messages: list[dict[str, str]], *, temperature: float | None = None
    ) -> T:
        profile = self.profile(role)
        json_schema = llm_schema(schema)
        convo = list(messages)
        last_error: Exception | None = None
        async with self._gpu:
            model_id = await self.models.ensure_loaded(profile)
            for attempt in range(1, self.settings.max_retries + 1):
                # Cool the model down a little on each retry.
                temp = profile.temperature if temperature is None else temperature
                temp = max(0.2, temp - 0.2 * (attempt - 1))
                reply = await self.client.chat(
                    model=model_id,
                    messages=convo,
                    temperature=temp,
                    max_tokens=profile.max_tokens,
                    json_schema=json_schema,
                    schema_name=schema.__name__,
                )
                try:
                    return schema.model_validate(extract_json(reply))
                except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                    last_error = exc
                    log.warning("%s attempt %d invalid: %s", schema.__name__, attempt, _short_error(exc))
                    convo = list(messages) + [
                        {"role": "assistant", "content": reply[:6000]},
                        {
                            "role": "user",
                            "content": "That reply was not valid JSON for the required schema:\n"
                            f"{_short_error(exc)}\nReply again with ONLY the corrected JSON object.",
                        },
                    ]
        raise StructuredOutputError(
            f"The model failed to produce valid {schema.__name__} after "
            f"{self.settings.max_retries} tries: {_short_error(last_error) if last_error else ''}"
        )
