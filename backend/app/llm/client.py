"""Thin async client for LM Studio's local server.

Uses two of LM Studio's APIs:
- OpenAI-compatible ``/v1/chat/completions`` for generation (with ``response_format``
  set to a JSON schema when we need structured output).
- The native REST API ``/api/v1/models`` (+ ``/load``, ``/unload``) to see which models
  are loaded and to swap them, since only one model fits in 8 GB of VRAM.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import LLMSettings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Something went wrong talking to the model server."""


class LLMBusy(LLMError):
    """The model is busy with live play; this optional call was left to the game's own text."""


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
    seconds: float = 0.0  # how long the request took, waiting for a model load included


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


Delta = Callable[[str], None]  # called with each new fragment of the answer as it streams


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

    async def _sse(
        self, path: str, body: dict[str, Any], refuse: Callable[[httpx.Response, str], None] | None = None
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """POST with streaming on and yield (event, data) for each server-sent event."""
        try:
            async with self._http.stream("POST", path, json=body) as resp:
                if not resp.is_success:
                    text = (await resp.aread()).decode("utf-8", "replace")
                    if refuse:
                        refuse(resp, text)
                    raise LLMError(f"LM Studio returned {resp.status_code} for {path}: {text[:500]}")
                event = ""
                async for line in resp.aiter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            return
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        yield event or str(data.get("type", "")), data
                        event = ""
        except httpx.ConnectError as exc:
            raise LLMUnavailable(
                f"Can't reach LM Studio at {self.settings.base_url}. "
                "Open LM Studio and start its local server (Developer tab)."
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMError(f"LM Studio timed out on {path}") from exc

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
        on_delta: Delta | None = None,
    ) -> ChatReply:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": on_delta is not None,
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
        if on_delta is not None:
            body["stream_options"] = {"include_usage": True}
            return await self._chat_stream(body, on_delta)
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

    async def _chat_stream(self, body: dict[str, Any], on_delta: Delta) -> ChatReply:
        content: list[str] = []
        thought: list[str] = []
        finish: str | None = None
        usage: dict[str, Any] = {}
        async for _, data in self._sse("/v1/chat/completions", body):
            if data.get("usage"):
                usage = data["usage"]
            for choice in data.get("choices") or []:
                delta = choice.get("delta") or {}
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    content.append(piece)
                    on_delta(piece)
                think = _reasoning_text(delta)
                if think:
                    thought.append(think)
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
        return ChatReply(
            content="".join(content), reasoning="".join(thought), finish_reason=finish, usage=usage
        )

    async def native_chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        reasoning: str,
        on_delta: Delta | None = None,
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
            "stream": on_delta is not None,
        }
        if system:
            body["system_prompt"] = system

        def refuse(resp: httpx.Response, text: str) -> None:
            if resp.status_code in (404, 405):
                raise ReasoningUnsupported(
                    "This LM Studio has no /api/v1/chat endpoint (update LM Studio)"
                )
            if resp.status_code in (400, 422) and "reason" in text.lower():
                raise ReasoningUnsupported(
                    f"The model won't take reasoning '{reasoning}': {text[:300]}"
                )

        if on_delta is not None:
            data: dict[str, Any] = {}
            streamed: list[str] = []
            async for event, item in self._sse("/api/v1/chat", body, refuse):
                if event == "message.delta" and isinstance(item.get("content"), str):
                    streamed.append(item["content"])
                    on_delta(item["content"])
                elif event == "chat.end":
                    data = item.get("result") or {}
                elif event == "error":
                    err = item.get("error") or {}
                    refuse(httpx.Response(400), str(err.get("message", "")))
                    log.warning("LM Studio stream error: %s", err)
            if not data:  # no chat.end: build the reply from what streamed
                data = {"output": [{"type": "message", "content": "".join(streamed)}]}
        else:
            resp = await self._request("POST", "/api/v1/chat", json=body)
            refuse(resp, resp.text)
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
