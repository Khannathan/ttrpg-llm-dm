"""Thin async client for LM Studio's local server.

Uses two of LM Studio's APIs:
- OpenAI-compatible ``/v1/chat/completions`` for generation (with ``response_format``
  set to a JSON schema when we need structured output).
- The native REST API ``/api/v1/models`` (+ ``/load``, ``/unload``) to see which models
  are loaded and to swap them, since only one model fits in 8 GB of VRAM.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import LLMSettings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Something went wrong talking to the model server."""


class LLMUnavailable(LLMError):
    """LM Studio isn't running or its server isn't started."""


class ModelManagementUnsupported(LLMError):
    """This LM Studio build has no /api/v1 model endpoints."""


class ReasoningUnsupported(LLMError):
    """The native chat endpoint is missing, or the model can't take this reasoning setting."""


@dataclass
class ChatReply:
    """What LM Studio sent back. Thinking models may put text in ``reasoning`` instead."""

    content: str
    reasoning: str = ""
    finish_reason: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    endpoint: str = "openai"


def _reasoning_text(message: dict[str, Any]) -> str:
    # LM Studio uses ``reasoning_content`` (its "separate reasoning" setting) or, for
    # some models, ``reasoning``; either can be a string or a list of parts.
    for key in ("reasoning_content", "reasoning"):
        value = message.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, list):
            parts = [
                p.get("text", "") if isinstance(p, dict) else str(p) for p in value
            ]
            if any(parts):
                return "".join(parts)
        if isinstance(value, dict) and value.get("content"):
            return str(value["content"])
    return ""


class LMStudioClient:
    def __init__(
        self, settings: LLMSettings, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.settings = settings
        headers = {"Content-Type": "application/json"}
        if settings.api_token:
            headers["Authorization"] = f"Bearer {settings.api_token}"
        self._http = httpx.AsyncClient(
            base_url=settings.base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(settings.request_timeout_s, connect=5.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            resp = await self._http.request(method, path, **kwargs)
        except httpx.ConnectError as exc:
            raise LLMUnavailable(
                f"Can't reach LM Studio at {self.settings.base_url}. "
                "Open LM Studio and start its local server (Developer tab)."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMError(f"LM Studio timed out on {path}") from exc
        return resp

    # ---- model management -------------------------------------------------

    async def list_models(self) -> list[dict[str, Any]]:
        """Models known to LM Studio, each with ``key`` and ``loaded_instances``."""
        resp = await self._request("GET", "/api/v1/models")
        if resp.status_code == 404:
            raise ModelManagementUnsupported("LM Studio has no /api/v1/models endpoint")
        _raise_for_status(resp)
        return list(resp.json().get("models", []))

    async def list_openai_models(self) -> list[str]:
        """Fallback listing via the OpenAI-compatible endpoint (ids only)."""
        resp = await self._request("GET", "/v1/models")
        _raise_for_status(resp)
        return [m["id"] for m in resp.json().get("data", [])]

    async def load_model(self, model: str, context_length: int | None = None) -> str:
        body: dict[str, Any] = {"model": model}
        if context_length:
            body["context_length"] = context_length
        log.info("Loading model %s (context %s)", model, context_length)
        resp = await self._request("POST", "/api/v1/models/load", json=body)
        _raise_for_status(resp)
        return str(resp.json().get("instance_id", model))

    async def unload_model(self, instance_id: str) -> None:
        log.info("Unloading model %s", instance_id)
        resp = await self._request(
            "POST", "/api/v1/models/unload", json={"instance_id": instance_id}
        )
        _raise_for_status(resp)

    # ---- generation -------------------------------------------------------

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
    ) -> ChatReply:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": json_schema,
                },
            }
        resp = await self._request("POST", "/v1/chat/completions", json=body)
        _raise_for_status(resp)
        data = resp.json()
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                f"Unexpected reply from LM Studio: {str(data)[:300]}"
            ) from exc
        content = message.get("content") or ""
        if isinstance(content, list):  # content parts
            content = "".join(
                p.get("text", "") if isinstance(p, dict) else str(p) for p in content
            )
        return ChatReply(
            content=str(content),
            reasoning=_reasoning_text(message),
            finish_reason=choice.get("finish_reason"),
            usage=data.get("usage") or {},
        )

    async def native_chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        reasoning: str,
    ) -> ChatReply:
        """LM Studio's own chat endpoint, the one that takes a reasoning setting.

        It has no JSON-schema option, so structured requests put the schema in the prompt.
        """
        system, text = _flatten(messages)
        body: dict[str, Any] = {
            "model": model,
            "input": text,
            "temperature": max(0.0, min(1.0, temperature)),
            "max_output_tokens": max_tokens,
            "reasoning": reasoning,
            "store": False,
            "stream": False,
        }
        if system:
            body["system_prompt"] = system
        resp = await self._request("POST", "/api/v1/chat", json=body)
        if resp.status_code in (404, 405):
            raise ReasoningUnsupported(
                "This LM Studio has no /api/v1/chat endpoint (update LM Studio)"
            )
        if resp.status_code in (400, 422) and "reason" in resp.text.lower():
            raise ReasoningUnsupported(
                f"The model won't take reasoning '{reasoning}': {resp.text[:300]}"
            )
        _raise_for_status(resp)
        data = resp.json()
        content, thought = [], []
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "message":
                content.append(str(item.get("content") or ""))
            elif item.get("type") == "reasoning":
                thought.append(str(item.get("content") or ""))
        stats = data.get("stats") or {}
        out_tokens = stats.get("total_output_tokens")
        finish = (
            "length"
            if isinstance(out_tokens, int) and out_tokens >= max_tokens
            else "stop"
        )
        return ChatReply(
            content="".join(content),
            reasoning="".join(thought),
            finish_reason=finish,
            usage=stats,
            endpoint="native",
        )


def _flatten(messages: list[dict[str, str]]) -> tuple[str, str]:
    """Chat messages as LM Studio's native chat takes them: a system prompt and one input."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    if len(rest) == 1:
        return system, rest[0]["content"]
    label = {"user": "USER", "assistant": "YOUR EARLIER REPLY"}
    turns = [
        f"[{label.get(m['role'], m['role'].upper())}]\n{m['content']}" for m in rest
    ]
    return system, "\n\n".join(turns)


def _raise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    detail = resp.text[:500]
    raise LLMError(
        f"LM Studio returned {resp.status_code} for {resp.request.url.path}: {detail}"
    )
