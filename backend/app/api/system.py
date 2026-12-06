"""Health, settings, and LM Studio status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.config import AppSettings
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
    return {"mode": "lmstudio", "reachable": True, "models": listing, "profiles": profiles}
