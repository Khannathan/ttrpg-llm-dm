"""Structured (JSON) generation with validation and retry.

Small local models drift from the format now and then. Every structured request:
1. sends the Pydantic model's JSON schema as LM Studio's ``response_format`` (grammar-
   constrained decoding, so the reply is usually valid on the first try);
2. pulls the JSON out of the reply even if the model wrapped it in prose or fences;
3. validates it with Pydantic (which also clamps numbers into legal ranges);
4. on failure, shows the model its own reply plus the error and asks again; a reply that
   ran out of tokens is first salvaged if it can be, else asked for afresh; one that ran
   out while thinking (with a reasoning setting on) is asked again with thinking off.
"""

from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

import asyncio
import contextvars
import copy
import json
import logging
import re
import time
from pathlib import Path
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import LLMSettings, ModelProfile, data_dir
from app.llm.client import ChatReply, LLMError, LMStudioClient, ReasoningUnsupported
from app.llm.activity import TRACKER
from app.llm.gate import BUDGET, LIVE, GpuGate
from app.llm.habits import HEADROOM, ModelHabits, thinking_tokens
from app.llm.models import ModelManager

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
Role = Literal["worldgen", "dm"]

# Which job a call is for (see LLMSettings.thinking). Unset: "worldgen" for the world
# model's calls, "play" for the DM model's.
LLM_JOB: ContextVar[str | None] = ContextVar("llm_job", default=None)


THINK_SHARE = 0.5  # a cut-off reply more than half thinking is retried with thinking off
# A job that thinks on purpose gets this many times its reply tokens (up to 3/4 of the
# context): Gemma 4 spent 4,000+ tokens thinking on a world-building list, so 4,096 cut
# 62 of 136 replies off before they answered.
THINK_ROOM = 3


@contextmanager
def job(name: str) -> Iterator[None]:
    """Run model calls as this job, so they use its thinking setting."""
    token = LLM_JOB.set(name)
    try:
        yield
    finally:
        LLM_JOB.reset(token)


def job_of(role: str) -> str:
    return LLM_JOB.get() or ("worldgen" if role == "worldgen" else "play")


def two_machines(llm: Any) -> bool:
    """Whether the world model and the DM model run on hardware of their own."""
    flag = getattr(llm, "two_machines", None)
    if flag is None:
        flag = getattr(getattr(llm, "settings", None), "two_machines", False)
    return bool(flag)


def side_role(llm: Any) -> Role:
    """Who writes background work nobody is waiting on (a new town's people, the journal):
    the world model when it has a machine of its own, so the DM is free for the next turn;
    otherwise the DM model, which is already loaded."""
    return "worldgen" if two_machines(llm) else "dm"


class StructuredOutputError(LLMError):
    """The model never produced JSON that matched the schema."""


# Where the story text goes while the model is still writing it. The play API sets this
# for the length of one request; each update carries the whole narration so far.
STREAM_SINK: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar(
    "stream_sink", default=None
)
STREAM_FIELD = "narration"


def partial_string_field(raw: str, key: str = STREAM_FIELD) -> str:
    """The value of a string field in JSON that is still being written.

    The DM's answer is a JSON object whose first key is the narration, so the narration
    can be shown while the rest is generated. Returns "" until the field has started.
    """
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*"', raw)
    if not m:
        return ""
    out: list[str] = []
    i = m.end()
    escapes = {"n": "\n", "t": "\t", "r": "", '"': '"', "\\": "\\", "/": "/", "b": "", "f": ""}
    while i < len(raw):
        ch = raw[i]
        if ch == '"':
            break
        if ch == "\\":
            if i + 1 >= len(raw):
                break  # the escape isn't complete yet
            nxt = raw[i + 1]
            if nxt == "u":
                code = raw[i + 2 : i + 6]
                if len(code) < 4:
                    break
                try:
                    out.append(chr(int(code, 16)))
                except ValueError:
                    pass
                i += 6
                continue
            out.append(escapes.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class _Relay:
    """Turns streamed fragments into narration updates for the sink."""

    def __init__(self, sink: Callable[[str], None], json_mode: bool):
        self.sink = sink
        self.json_mode = json_mode
        self.raw: list[str] = []
        self.sent = ""

    def __call__(self, piece: str) -> None:
        self.raw.append(piece)
        raw = "".join(self.raw)
        text = partial_string_field(raw) if self.json_mode else strip_thinking(raw)
        if text and text != self.sent:
            self.sent = text
            try:
                self.sink(text)
            except Exception as exc:  # noqa: BLE001 - showing progress must never break a turn
                log.debug("stream sink failed: %s", exc)


def _relay(json_mode: bool) -> _Relay | None:
    sink = STREAM_SINK.get()
    return _Relay(sink, json_mode) if sink else None


def llm_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for ``model`` with every ``$ref`` inlined.

    llama.cpp's grammar converter (used by LM Studio) handles plain nested schemas most
    reliably, so we expand ``$defs`` and drop ``title`` noise.
    """
    schema = _expanded(model)
    _require_all(schema)
    return schema


def _expanded(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON schema with ``$ref``s inlined and titles and defaults dropped;
    ``required`` lists are left as pydantic wrote them."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def expand(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                merged = {
                    **copy.deepcopy(defs[name]),
                    **{k: v for k, v in node.items() if k != "$ref"},
                }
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

    return expand(raw)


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
    text = strip_thinking(text)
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


_RUN = 24  # the same character this many times in a row: the model is stuck in a loop
_SENTENCE_END = re.compile(r"[.!?…]")


def _tidy_cut_string(text: str) -> str:
    """The end of a string value the reply broke off in: back to its last full sentence."""
    ends = list(_SENTENCE_END.finditer(text))
    if ends:
        text = text[: ends[-1].end()]
    text = text.rstrip()
    while text.endswith("\\") and not text.endswith("\\\\"):
        text = text[:-1]  # half an escape
    return text


_PRUNE_ROUNDS = 6


def _quiet(gen: Callable[[str], Iterator[Any]], text: str) -> Iterator[Any]:
    try:
        yield from gen(text)
    except json.JSONDecodeError:
        return


def _drop_bad_items(data: Any, exc: ValidationError) -> bool:
    """Remove every list item an error points into (the innermost list on its path).
    False when an error isn't inside a list item, so nothing can be dropped."""
    doomed: dict[int, tuple[list[Any], set[int]]] = {}
    for err in exc.errors():
        loc = list(err["loc"])
        cut = max((i for i, k in enumerate(loc) if isinstance(k, int)), default=None)
        if cut is None:
            return False
        node = data
        try:
            for k in loc[:cut]:
                node = node[k]
        except (KeyError, IndexError, TypeError):
            return False
        if not isinstance(node, list):
            return False
        doomed.setdefault(id(node), (node, set()))[1].add(loc[cut])
    for node, idx in doomed.values():
        for i in sorted(idx, reverse=True):
            if i < len(node):
                del node[i]
    return bool(doomed)


_SALVAGE_TRIES = 400  # repairs to try, each one item shorter


def salvage_candidates(text: str) -> Iterator[Any]:
    """Best effort on a reply that broke off: a model that ran out of tokens, or one stuck
    repeating a character (Gemma once closed a string with a curly quote, so the string
    never ended, and then wrote zeros until the limit).

    Cuts the reply at the loop, ends an unfinished string at its last full sentence, and
    closes whatever is still open. If that doesn't parse, drops back to the last complete
    item, then the one before, and so on: each parsed repair is yielded in turn, longest
    first, so a caller can keep the first that also passes its schema.
    """
    text = strip_thinking(text)
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise json.JSONDecodeError("No JSON object found", text, 0)
    s = text[start:]
    stack: list[str] = []
    commas: list[tuple[int, tuple[str, ...]]] = []
    in_str = esc = False
    str_start = 0
    run_ch, run_len = "", 0
    cut = len(s)
    for i, ch in enumerate(s):
        if ch.isspace():
            run_ch, run_len = "", 0
        elif ch == run_ch:
            run_len += 1
            if run_len >= _RUN:
                cut = i - run_len + 1
                break
        else:
            run_ch, run_len = ch, 1
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str, str_start = True, i
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            if not stack:
                yield json.loads(s[: i + 1])
                return
        elif ch == ",":
            commas.append((i, tuple(stack)))
    if in_str:
        head = s[: str_start + 1] + _tidy_cut_string(s[str_start + 1 : cut]) + '"'
    else:
        head = s[:cut].rstrip().rstrip(",")
    candidates = [head + "".join(reversed(stack))]
    candidates += [s[:pos] + "".join(reversed(st)) for pos, st in reversed(commas)]
    for candidate in candidates:
        try:
            yield json.loads(candidate)
        except json.JSONDecodeError:
            continue


def salvage_json(text: str) -> Any:
    """The longest repair of a reply that broke off (see ``salvage_candidates``).
    Raises JSONDecodeError when nothing can be saved."""
    for data in salvage_candidates(text):
        return data
    raise json.JSONDecodeError("The reply broke off and couldn't be repaired", text, 0)


_THINK_BLOCKS = [
    re.compile(r"<think>.*?</think>", re.DOTALL),
    re.compile(r"<thinking>.*?</thinking>", re.DOTALL),
    # Gemma 4 marks its thinking as a "thought" channel.
    re.compile(r"<\|channel\|?>\s*thought.*?<\|?channel\|>", re.DOTALL),
]


def strip_thinking(text: str) -> str:
    """Remove thinking blocks some models write before their answer."""
    text = text.strip()
    for pattern in _THINK_BLOCKS:
        text = pattern.sub("", text)
    # An unclosed thinking block: keep whatever follows the last closing marker, if any.
    for closer in ("</think>", "<channel|>", "<|channel|>"):
        if closer in text:
            text = text.rsplit(closer, 1)[1]
    return text.replace("<|think|>", "").strip()


def _has_json(text: str) -> bool:
    try:
        extract_json(text)
        return True
    except (json.JSONDecodeError, ValueError):
        return False


class ReplyLog:
    """Every raw model reply, appended to a JSON-lines file, so problems can be diagnosed.

    The file is ``data/logs/llm-replies.jsonl``; it is rotated at about 5 MB.
    """

    MAX_BYTES = 5_000_000

    def __init__(self, path: Path | None = None):
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or data_dir() / "logs" / "llm-replies.jsonl"

    def write(self, **entry: Any) -> None:
        try:
            path = self.path
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > self.MAX_BYTES:
                path.replace(path.with_suffix(".old.jsonl"))
            entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:  # logging must never break the game
            log.warning("Couldn't write the model reply log: %s", exc)


SHAPE_INTRO = (
    "ANSWER FORMAT: reply with ONLY one JSON object, no other text and no thinking out loud, "
    "in the shape below. Text after // is guidance, not part of the JSON. Fields marked "
    "(optional) may be left out when they don't apply.\n"
)


def _shape(node: dict[str, Any], indent: str) -> str:
    """One value of the answer, written the way a person would sketch it."""
    if "anyOf" in node:
        options = [o for o in node["anyOf"] if o.get("type") != "null"]
        nullable = len(options) < len(node["anyOf"])
        inner = " or ".join(_shape(o, indent) for o in options) or "null"
        return f"null or {inner}" if nullable else inner
    if "enum" in node:
        return "|".join(json.dumps(v) for v in node["enum"])
    kind = node.get("type")
    if kind == "object" and "properties" in node:
        return _object_shape(node, indent)
    if kind == "array":
        item = _shape(node.get("items", {}), indent)
        most = node.get("maxItems")
        least = node.get("minItems")
        size = (
            f" ({least}-{most} items)" if least and most else f" (up to {most})" if most else ""
        )
        return f"[{item}, ...]{size}"
    if kind == "integer":
        lo, hi = node.get("minimum"), node.get("maximum")
        return f"integer {lo} to {hi}" if lo is not None and hi is not None else "integer"
    if kind == "boolean":
        return "true|false"
    if kind == "number":
        return "number"
    return "string"


def _object_shape(node: dict[str, Any], indent: str) -> str:
    required = set(node.get("required", []))
    inner = indent + "  "
    fields = list(node.get("properties", {}).items())
    lines = []
    for i, (name, sub) in enumerate(fields):
        note = sub.get("description", "")
        if name not in required:
            note = f"(optional) {note}".strip()
        comma = "," if i < len(fields) - 1 else ""  # none after the last: keep it JSON-like
        line = f'{inner}"{name}": {_shape(sub, inner)}{comma}'
        if note:
            line += f" // {note}"
        lines.append(line)
    return "{\n" + "\n".join(lines) + f"\n{indent}}}"


def answer_shape(model: type[BaseModel]) -> str:
    """A compact description of the JSON answer for the prompt.

    LM Studio's native endpoint (the one that can turn thinking off) has no schema option,
    so the answer's shape goes in the prompt. A sketch with short notes is a fraction of
    the size of the JSON schema, and it sits in the system prompt, which stays the same
    from turn to turn so LM Studio can reuse it from its prompt cache.
    """
    root = _expanded(model)
    root.pop("description", None)
    return SHAPE_INTRO + _object_shape(root, "")


def with_shape(messages: list[dict[str, str]], shape: str) -> list[dict[str, str]]:
    """The messages with the answer's shape at the end of the system prompt."""
    out = [dict(m) for m in messages]
    if out and out[0]["role"] == "system":
        out[0]["content"] = f"{out[0]['content']}\n\n{shape}"
    else:
        out.insert(0, {"role": "system", "content": shape})
    return out


def unwrap(data: Any, json_schema: dict[str, Any]) -> Any:
    """Undo the common ways a model wraps its answer when the schema is in the prompt:
    {"properties": {...}}, or {"<SchemaName>": {...}}, around the object we asked for."""
    want = set(json_schema.get("properties", {}))
    for _ in range(2):
        if not isinstance(data, dict) or not want or want & set(data):
            return data
        inner = [v for v in data.values() if isinstance(v, dict)]
        if len(inner) == 1 and want & set(inner[0]):
            data = inner[0]
        elif isinstance(data.get("properties"), dict):
            data = data["properties"]
        else:
            return data
    return data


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
        self,
        role: Role,
        schema: type[T],
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> T: ...

    async def generate_text(
        self,
        role: Role,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> str: ...


class LMStudioService:
    """The real service: model swapping + structured output over LM Studio."""

    def __init__(
        self,
        settings: LLMSettings,
        client: LMStudioClient | None = None,
        reply_log: ReplyLog | None = None,
        habits: ModelHabits | None = None,
    ):
        self.settings = settings
        self.habits = habits or ModelHabits()
        self.client = client or LMStudioClient(settings)
        self.models = ModelManager(
            self.client, manage=settings.manage_models, keep_others=settings.two_machines
        )
        self.replies = reply_log or ReplyLog()
        # Roles whose reasoning setting LM Studio refused; they fall back to "auto".
        self._native_refused: set[str] = set()
        # One GPU: up to ``parallel`` generations at once on the loaded model, first come first served.
        # Two machines: each role gets its own queue, so the models never wait for each other.
        self._gpu = GpuGate(settings.parallel)
        self._gates: dict[str, GpuGate] = (
            {"worldgen": GpuGate(settings.parallel), "dm": GpuGate(settings.parallel)}
            if settings.two_machines
            else {}
        )
        self._loading = asyncio.Lock()
        self.last_used = 0.0  # when anything but art last asked the model
        self.last_used_by: dict[str, float] = {}  # the same, per role

    def gate(self, role: Role) -> GpuGate:
        """The queue a role's requests wait in: one shared queue, or one per machine."""
        return self._gates.get(role, self._gpu)

    @asynccontextmanager
    async def _use(self, role: Role, model: str, shape: str | None = None, what: str | None = None) -> AsyncIterator[None]:
        """Wait for the role's model, noted for the World builder panel (llm/activity.py)."""
        with TRACKER.request(role, model, job_of(role), shape) as act:
            if what:
                act.what = what
            async with self.gate(role).use(model):
                act.start()
                yield

    def crowded(self, role: Role, limit: int = 2) -> bool:
        """Are ``limit`` or more live requests already waiting for this role's model? Then
        a call that only adds colour (a scene, a round's summary) is better left to code."""
        return self.gate(role).waiting(LIVE) >= limit

    def _room(self, role: Role, profile: ModelProfile) -> int:
        """Reply tokens for this request. An answer alone gets the caller's budget (or the
        profile's). Thinking needs room on top: a job that thinks on purpose gets
        ``THINK_ROOM`` times the profile's, and a model that thinks whatever it is told
        (``habits``) gets the most it has been seen to think, plus a margin. Never more
        than 3/4 of the context, which the prompt shares."""
        ceiling = max(profile.max_tokens, profile.context_length * 3 // 4)
        cap = BUDGET.get()
        if self._native(role):
            if profile.reasoning == "off":
                return max(64, min(profile.max_tokens, cap)) if cap else profile.max_tokens
            return min(ceiling, profile.max_tokens * THINK_ROOM)
        base = max(64, min(profile.max_tokens, cap)) if cap else profile.max_tokens
        thinks = self.habits.thinks(profile.model)
        if thinks:
            return min(ceiling, base + int(thinks * HEADROOM))
        return base

    def busy(self) -> bool:
        """Is any model working or has anything waiting?"""
        return any(g.locked() for g in (self._gpu, *self._gates.values()))

    def profile(self, role: Role) -> ModelProfile:
        """The role's model, with the thinking its current job asks for."""
        base = self.settings.worldgen if role == "worldgen" else self.settings.dm
        think = (self.settings.thinking or {}).get(job_of(role), "model")
        if think != "model" and think != base.reasoning:
            return base.model_copy(update={"reasoning": think})
        return base

    async def aclose(self) -> None:
        await self.client.aclose()

    def _log(self, reply: ChatReply, **info: Any) -> None:
        self.replies.write(
            **info,
            finish_reason=reply.finish_reason,
            usage=reply.usage,
            endpoint=reply.endpoint,
            seconds=round(reply.seconds, 1),
            thinking_tokens=thinking_tokens(reply),
            content=reply.content[:20000],
            reasoning=reply.reasoning[:20000],
        )

    def _native(self, role: Role) -> bool:
        profile = self.profile(role)
        return (
            profile.reasoning != "auto"
            and role not in self._native_refused
            and not self.habits.refuses(profile.model)
        )

    async def _chat(self, *args: Any, **kw: Any) -> ChatReply:
        """One request (``_ask``), timed for the reply log."""
        t0 = time.monotonic()
        reply = await self._ask(*args, **kw)
        reply.seconds = time.monotonic() - t0
        return reply

    async def _ask(
        self,
        role: Role,
        model_id: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        on_delta: Any = None,
        shape: str | None = None,
        reasoning: str | None = None,
    ) -> ChatReply:
        """One request: LM Studio's native chat when a reasoning setting is chosen
        (it's the endpoint that honours it), else the OpenAI-compatible one, which
        constrains the answer to ``json_schema`` itself. ``reasoning`` overrides the
        profile's for this one request (thinking turned off after it ate a reply)."""
        profile = self.profile(role)
        if job_of(role) != "art":
            self.last_used = time.time()
            self.last_used_by[role] = self.last_used  # the art worker waits for the model to go quiet
        if self._native(role):
            try:
                return await self.client.native_chat(
                    model=model_id,
                    messages=with_shape(messages, shape) if shape else messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    reasoning=reasoning or profile.reasoning,
                    on_delta=on_delta,
                )
            except ReasoningUnsupported as exc:
                if reasoning and reasoning != profile.reasoning:
                    # The model won't take the override: ask again with its own setting.
                    return await self._ask(role, model_id, messages, temperature, max_tokens, json_schema,
                                           schema_name, on_delta, shape)  # fmt: skip
                log.warning(
                    "%s; using LM Studio's default reasoning for the %s model",
                    exc,
                    role,
                )
                self.replies.write(
                    role=role, model=model_id, note=f"fallback to auto reasoning: {exc}"
                )
                self._native_refused.add(role)
                self.habits.note_refused(profile.model)
        reply = await self.client.chat(
            model=model_id,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
            schema_name=schema_name,
            on_delta=on_delta,
        )
        # The game couldn't choose this model's thinking: learn how much room it takes.
        self.habits.note_reply(profile.model, reply)
        return reply

    async def warm(self, role: Role) -> str:
        """Load this role's model now, so the first turn doesn't wait for it.

        Returns "ready", or "busy" when another generation holds the GPU (it will be
        loaded when that finishes and the turn needs it).
        """
        if self.gate(role).locked():
            return "busy"
        profile = self.profile(role)
        what = f"Loading the {'world' if role == 'worldgen' else 'DM'} model"
        async with self._use(role, profile.model, what=what):
            async with self._loading:
                model_id = await self.models.ensure_loaded(profile)
            if not self.models.manage or self.models._supported is False:
                # No load endpoint: a one-token request makes LM Studio load it (JIT).
                await self.client.chat(
                    model=model_id,
                    messages=[{"role": "user", "content": "Hi"}],
                    temperature=0,
                    max_tokens=1,
                )
        return "ready"

    async def generate_text(
        self,
        role: Role,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> str:
        profile = self.profile(role)
        async with self._use(role, profile.model):
            async with self._loading:
                model_id = await self.models.ensure_loaded(profile)
            reply = await self._chat(
                role,
                model_id,
                messages,
                profile.temperature if temperature is None else temperature,
                self._room(role, profile),
                on_delta=_relay(json_mode=False),
            )
        self._log(reply, role=role, model=model_id, schema=None, attempt=1, mode="text")
        text = strip_thinking(reply.content)
        if not text and reply.reasoning:
            # Everything came back as "reasoning": use its tail, the likeliest answer.
            text = strip_thinking(reply.reasoning)
        if not text:
            raise LLMError(self._empty_hint(reply, profile))
        return text

    def _salvage(self, schema: type[T], text: str, json_schema: dict[str, Any]) -> T | None:
        """The usable part of a reply that ran out of tokens, if it passes validation."""
        # The longest repair may end in a half-written item (a region without its last
        # fields): step back one item at a time until what is left passes the schema.
        try:
            for i, raw in enumerate(salvage_candidates(text)):
                if i >= _SALVAGE_TRIES:
                    break
                try:
                    data = schema.model_validate(unwrap(raw, json_schema))
                except (ValidationError, ValueError):
                    continue
                log.info("%s: kept what the model wrote before it was cut off", schema.__name__)
                return data
        except json.JSONDecodeError:
            pass
        return None

    def _pruned(self, schema: type[T], text: str, json_schema: dict[str, Any]) -> T | None:
        """Last resort: the reply with its invalid list items left out (a class missing a
        field, a status with a part the game doesn't know), if what remains validates."""
        try:
            data = extract_json(text)
        except (json.JSONDecodeError, ValueError):
            data = next(iter(_quiet(salvage_candidates, text)), None)
        if data is None:
            return None
        data = copy.deepcopy(unwrap(data, json_schema))
        for _ in range(_PRUNE_ROUNDS):
            try:
                return schema.model_validate(data)
            except ValidationError as exc:
                if not _drop_bad_items(data, exc):
                    return None
        return None

    def _thought_too_long(self, role: Role, reply: ChatReply) -> bool:
        """A reply cut off by its token limit with most of it spent thinking."""
        if reply.finish_reason != "length" or not self._native(role) or self.profile(role).reasoning == "off":
            return False
        return len(reply.reasoning) > THINK_SHARE * (len(reply.reasoning) + len(reply.content))

    def _empty_hint(self, reply: ChatReply, profile: ModelProfile) -> str:
        if reply.finish_reason == "length":
            return (
                f"the model used all {profile.max_tokens} reply tokens (probably thinking) "
                "before answering. Raise max_tokens and context_length in settings, or turn "
                "thinking off for this model in LM Studio."
            )
        return "the model sent an empty reply."

    async def generate_json(
        self,
        role: Role,
        schema: type[T],
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
    ) -> T:
        """Ask for JSON matching ``schema``, retrying with feedback until it validates.

        Thinking models can trip this up: LM Studio may return the answer in a separate
        reasoning field, or the model may spend every token thinking. So the answer is
        looked for in both fields; an empty reply that ran out of tokens is retried with
        more room; and an empty reply under LM Studio's schema constraint is retried
        with the schema written into the prompt instead.
        """
        profile = self.profile(role)
        json_schema = llm_schema(schema)
        shape = answer_shape(schema)
        convo = list(messages)
        use_format = True
        max_tokens = self._room(role, profile)
        problems: list[str] = []
        answers: list[str] = []  # every non-empty reply, for the last-resort pruning
        think: str | None = None  # "off" once thinking has eaten a whole reply
        async with self._use(role, profile.model, schema.__name__):
            async with self._loading:
                model_id = await self.models.ensure_loaded(profile)
            for attempt in range(1, self.settings.max_retries + 1):
                # Cool the model down a little on each retry.
                temp = profile.temperature if temperature is None else temperature
                temp = max(0.2, temp - 0.2 * (attempt - 1))
                if self._native(role) or use_format:
                    # The native endpoint gets the answer's shape in the system prompt.
                    reply = await self._chat(
                        role,
                        model_id,
                        convo,
                        temp,
                        max_tokens,
                        json_schema,
                        schema.__name__,
                        on_delta=_relay(json_mode=True),
                        shape=shape,
                        reasoning=think,
                    )
                else:
                    t0 = time.monotonic()
                    reply = await self.client.chat(
                        model=model_id,
                        messages=with_shape(convo, shape),
                        temperature=temp,
                        max_tokens=max_tokens,
                        on_delta=_relay(json_mode=True),
                    )
                    reply.seconds = time.monotonic() - t0
                    self.habits.note_reply(profile.model, reply)
                if reply.endpoint == "native":
                    mode = f"native, reasoning {think or profile.reasoning}"
                else:
                    mode = "schema" if use_format else "prompt"
                self._log(
                    reply,
                    role=role,
                    model=model_id,
                    schema=schema.__name__,
                    attempt=attempt,
                    mode=mode,
                    max_tokens=max_tokens,
                )
                text = reply.content
                if self._thought_too_long(role, reply):
                    # Thinking took (nearly) the whole reply: the next try answers without it.
                    think = "off"
                if not _has_json(text) and _has_json(reply.reasoning):
                    log.info(
                        "%s: the answer came back in the reasoning field",
                        schema.__name__,
                    )
                    text = reply.reasoning
                if not strip_thinking(text):
                    # Nothing usable at all.
                    problems.append(self._empty_hint(reply, profile))
                    log.warning(
                        "%s attempt %d: empty reply (finish: %s)",
                        schema.__name__,
                        attempt,
                        reply.finish_reason,
                    )
                    if reply.finish_reason == "length":
                        max_tokens = min(
                            max(max_tokens * 2, self._room(role, profile)),
                            max(profile.max_tokens, profile.context_length * 3 // 4),
                        )
                    use_format = not use_format if attempt == 1 else False
                    convo = list(messages)
                    continue
                answers.append(text)
                try:
                    return schema.model_validate(unwrap(extract_json(text), json_schema))
                except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                    # A reply can break off with finish "stop" too (LM Studio ended it, or
                    # the model closed early): keep its whole items whatever the reason.
                    # A reply that is complete JSON is only re-checked as it is.
                    saved = self._salvage(schema, text, json_schema)
                    if saved is not None:
                        return saved
                    problems.append(_short_error(exc))
                    log.warning(
                        "%s attempt %d invalid: %s",
                        schema.__name__,
                        attempt,
                        _short_error(exc),
                    )
                    if reply.finish_reason == "length":
                        # A reply that broke off isn't shown back: the model would copy it,
                        # loop and all. Ask afresh, for a shorter answer, with more room.
                        max_tokens = min(
                            max(max_tokens * 2, self._room(role, profile)),
                            max(profile.max_tokens, profile.context_length * 3 // 4),
                        )
                        convo = list(messages) + [
                            {
                                "role": "user",
                                "content": "Your last answer was cut off before it ended. "
                                "Write it again, keeping every text field brief, and close "
                                "every string with a plain \" quote.",
                            }
                        ]
                        continue
                    convo = list(messages) + [
                        {"role": "assistant", "content": strip_thinking(text)[:6000]},
                        {
                            "role": "user",
                            "content": "That reply was not valid JSON for the required schema:\n"
                            f"{_short_error(exc)}\nReply again with ONLY the corrected JSON object.",
                        },
                    ]
            for text in reversed(answers):
                kept = self._pruned(schema, text, json_schema)
                if kept is not None:
                    log.warning("%s: kept the valid items of a reply, leaving out the rest", schema.__name__)
                    return kept
        last = problems[-1] if problems else ""
        raise StructuredOutputError(
            f"The model failed to produce valid {schema.__name__} after "
            f"{self.settings.max_retries} tries: {last} "
            f"The raw replies are saved in {self.replies.path}"
        )
