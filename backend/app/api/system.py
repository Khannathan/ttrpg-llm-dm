"""Health, settings, and LM Studio status."""

from __future__ import annotations

from typing import Any

import time
from typing import Literal

from fastapi import APIRouter, Request

from app.config import AppSettings
from app.llm.habits import ModelHabits
from app.llm.client import LLMError, LMStudioClient, ModelManagementUnsupported
from app.llm.models import resolve_model_key

router = APIRouter(prefix="/api", tags=["system"])


def _state(request: Request):
    return request.app.state.app


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/settings", response_model=AppSettings)
def get_settings(request: Request) -> AppSettings:
    return _state(request).settings.get()


@router.put("/settings", response_model=AppSettings)
async def put_settings(body: AppSettings, request: Request) -> AppSettings:
    state = _state(request)
    saved = state.settings.save(body)
    await state.reload_llm()
    return saved


@router.get("/llm/status")
async def llm_status(request: Request) -> dict[str, Any]:
    """Is LM Studio up, which models are downloaded/loaded, and do our profiles match one?"""
    settings = _state(request).settings.get().llm
    if settings.fake:
        return {"mode": "fake", "reachable": True, "models": [], "profiles": {}}
    client = LMStudioClient(settings)
    try:
        try:
            models = await client.list_models()
            listing = [
                {
                    "key": m["key"],
                    "display_name": m.get("display_name", m["key"]),
                    "params": m.get("params_string"),
                    "size_bytes": m.get("size_bytes"),
                    "loaded": bool(m.get("loaded_instances")),
                }
                for m in models
                if m.get("type", "llm") in ("llm", "vlm")
            ]
        except ModelManagementUnsupported:
            listing = [{"key": k, "display_name": k, "loaded": None} for k in await client.list_openai_models()]
    except LLMError as exc:
        return {"mode": "lmstudio", "reachable": False, "error": str(exc), "models": [], "profiles": {}}
    finally:
        await client.aclose()
    keys = [m["key"] for m in listing]
    profiles = {
        role: {"configured": p.model, "resolved": resolve_model_key(p.model, keys)}
        for role, p in (("worldgen", settings.worldgen), ("dm", settings.dm))
    }
    habits = ModelHabits()
    for role, p in (("worldgen", settings.worldgen), ("dm", settings.dm)):
        h = habits.get(p.model)
        # A model LM Studio won't let us set thinking for, which thinks anyway: say so.
        profiles[role]["always_thinks"] = int(h.get("thinks", 0)) if h.get("refuses") or p.reasoning == "auto" else 0
    return {"mode": "lmstudio", "reachable": True, "models": listing, "profiles": profiles}


@router.post("/llm/warm")
async def llm_warm(request: Request, role: Literal["dm", "worldgen"] = "dm") -> dict[str, Any]:
    """Load a role's model ahead of time (the Play page asks for the DM when it opens)."""
    llm = _state(request).llm
    started = time.monotonic()
    warm = getattr(llm, "warm", None)
    if warm is None:
        return {"status": "ready", "seconds": 0}
    try:
        status = await warm(role)
    except LLMError as exc:
        return {"status": "error", "error": str(exc), "seconds": round(time.monotonic() - started, 1)}
    return {"status": status, "seconds": round(time.monotonic() - started, 1)}


BENCH_PROMPT = [
    {"role": "system", "content": "You are the narrator of a fantasy adventure."},
    {"role": "user", "content": "In about 120 words, describe a traveller arriving at a river town at dusk."},
]


@router.post("/llm/bench")
async def llm_bench(request: Request, slots: int = 4) -> dict[str, Any]:
    """How fast the DM model answers 1, 2 and up to ``slots`` requests at once.

    Each round sends that many short narrations together and times them. More at once is
    worth it when the total output per second grows clearly; LM Studio's own "Max Concurrent
    Predictions" for the model must be at least the number chosen.
    """
    import asyncio

    from app.llm import make_llm_service

    settings = _state(request).settings.get().llm
    slots = max(1, min(4, slots))
    rounds = []
    for n in sorted({1, 2, slots} if slots > 1 else {1}):
        trial = settings.model_copy(deep=True)
        trial.parallel = n
        trial.dm.max_tokens = 220
        service = make_llm_service(trial)
        try:
            await service.generate_text("dm", BENCH_PROMPT)  # loads the model; not timed
            started = time.monotonic()
            texts = await asyncio.gather(*(service.generate_text("dm", BENCH_PROMPT) for _ in range(n)))
            seconds = max(0.01, time.monotonic() - started)
        except LLMError as exc:
            return {"error": str(exc), "rounds": rounds}
        finally:
            await service.aclose()
        words = sum(len(t.split()) for t in texts)
        rounds.append({"slots": n, "seconds": round(seconds, 1), "words": words, "words_per_s": round(words / seconds, 1)})
    best = rounds[0]
    for r in rounds[1:]:
        if r["words_per_s"] >= best["words_per_s"] * 1.15:
            best = r
    return {"rounds": rounds, "recommended": best["slots"]}


ART_BENCH_SUBJECTS = [
    ("card", "Strike", "Longsword: Strike. Attack: deal damage"),
    ("card", "Brace", "Chain mail: Brace. Guard"),
    ("card", "Searing Burst", "Spell: fire damage to a row, burning"),
    ("card", "Mend", "Amulet: Mend. Heal yourself"),
    ("card", "Volley", "Bow: Volley. Attack every foe"),
    ("card", "Wrap", "Cloak: Wrap. Gain Ward"),
    ("card", "Shield Bash", "Shield: Bash. Damage and Guard"),
    ("card", "Spark", "Ring: Spark. Lightning damage"),
    ("card", "Second Wind", "Heal and draw a card"),
    ("card", "Cleave", "Battleaxe: Cleave. Damage two foes"),
    ("foe", "Ash Wolf", "A grey wolf with smouldering fur. Snapping jaws"),
    ("foe", "Bandit", "A thug with a club"),
    ("foe", "Bog Crawler", "A many-legged swamp spider"),
    ("foe", "Grave Wight", "An undead knight in rusted mail"),
    ("foe", "Carrion Crow", "A huge black bird"),
    ("foe", "Cave Ooze", "A creeping slime"),
    ("foe", "Cultist", "A robed figure with a dagger"),
    ("foe", "Boar", "A tusked wild boar"),
    ("boss", "Old Cinderwyrm", "A huge dragon breathing fire"),
    ("boss", "Hill Giant", "A giant with a tree-trunk club"),
]


@router.post("/llm/bench/art")
async def art_bench(request: Request, n: int = 20) -> dict[str, Any]:
    """Draw the same designs with thinking off and low, and keep whichever the checker
    passes more often (the faster one on a tie). Saves the winner as the art job's thinking.
    Several minutes: every drawing is a model call."""
    from app.art import frame
    from app.art.draw import Drawing, messages
    from app.llm import make_llm_service
    from app.llm.structured import job

    state = _state(request)
    settings = state.settings.get()
    role = settings.llm.art_model if settings.llm.art_model != "off" else "worldgen"
    subjects = [
        {"key": f"bench:{i}", "kind": k, "name": name, "text": text}
        for i, (k, name, text) in enumerate(ART_BENCH_SUBJECTS[: max(1, min(len(ART_BENCH_SUBJECTS), n))])
    ]
    results = []
    for think in ("off", "low"):
        trial = settings.llm.model_copy(deep=True)
        trial.thinking = {**trial.thinking, "art": think}
        service = make_llm_service(trial)
        passed, failed, started = 0, 0, time.monotonic()
        try:
            for s in subjects:
                width, height = frame.size_for(s["kind"])
                try:
                    with job("art"):
                        out = await service.generate_json(role, Drawing, messages(s), temperature=0.7)
                    ok = frame.clean(out.rows, width, height) is not None
                except LLMError:
                    ok = False
                passed += ok
                failed += not ok
        finally:
            await service.aclose()
        seconds = round(time.monotonic() - started, 1)
        results.append({"thinking": think, "passed": passed, "failed": failed, "seconds": seconds})
    best = max(results, key=lambda r: (r["passed"], -r["seconds"]))
    settings.llm.thinking = {**settings.llm.thinking, "art": best["thinking"]}
    state.settings.save(settings)
    await state.reload_llm()
    return {"model": role, "results": results, "chosen": best["thinking"]}
