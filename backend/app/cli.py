"""Command line tools, handy before the browser UI exists.

    python -m app.cli check                      # is LM Studio reachable, are the models there?
    python -m app.cli check --try                # ...and can each model answer in JSON?
    python -m app.cli generate "a drowned empire ruled by pirate queens" --size small
    python -m app.cli show <world_id>            # print the world summary and an ASCII map
    python -m app.cli list

Add --fake to use the built-in fake model instead of LM Studio.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from app.config import SettingsStore, data_dir
from app.llm import make_llm_service
from app.llm.client import LLMError, LMStudioClient
from app.llm.models import resolve_model_key
from app.storage.world_store import WorldRegistry, WorldStore
from app.worldgen.pipeline import STEPS, WorldGenerator
from app.worldgen.settings import WorldSettings

GLYPH = {
    "ocean": "~", "shallows": "-", "lake": "o", "river": "=", "plains": ".", "forest": "T", "jungle": "J", "hills": "n",
    "mountains": "^", "desert": ":", "swamp": "%", "tundra": "*", "badlands": "x",
}  # fmt: skip


async def try_models(settings) -> bool:
    """Ask each model for a tiny JSON answer, the way world building and the DM do."""
    from pydantic import BaseModel

    from app.llm.structured import LMStudioService

    class Probe(BaseModel):
        town_name: str
        population: int

    service = LMStudioService(settings)
    ok = True
    try:
        for role in ("worldgen", "dm"):
            profile = service.profile(role)
            print(
                f"\nAsking {profile.model} for a small JSON answer (loading it may take a minute)..."
            )
            started = time.monotonic()
            try:
                answer = await service.generate_json(
                    role,
                    Probe,
                    [
                        {
                            "role": "user",
                            "content": "Invent a small fantasy fishing town.",
                        }
                    ],
                )
                print(
                    f"  OK in {time.monotonic() - started:.0f}s: {answer.town_name}, population {answer.population}"
                )
            except LLMError as exc:
                ok = False
                print(f"  FAILED: {exc}")
    finally:
        await service.aclose()
    print(f"\nEvery raw reply is saved in {service.replies.path}")
    if not ok:
        print("Send that file along if you need help.")
    return ok


async def cmd_check(fake: bool, try_them: bool = False) -> int:
    settings = SettingsStore().get().llm
    if fake or settings.fake:
        print("Using the fake model; LM Studio is not needed.")
        return 0
    client = LMStudioClient(settings)
    try:
        models = await client.list_models()
    except LLMError as exc:
        print(f"Problem: {exc}")
        return 1
    finally:
        await client.aclose()
    keys = [m["key"] for m in models if m.get("type", "llm") in ("llm", "vlm")]
    print(f"LM Studio is up at {settings.base_url}. Downloaded LLMs:")
    for m in models:
        loaded = " (loaded)" if m.get("loaded_instances") else ""
        print(f"  - {m['key']}{loaded}")
    ok = True
    for role, profile in (("world building", settings.worldgen), ("DM", settings.dm)):
        found = resolve_model_key(profile.model, keys)
        print(f"{role}: '{profile.model}' -> {found or 'NOT FOUND'}")
        ok &= found is not None
    if not ok:
        print(
            f"Set the right model keys in {SettingsStore().path} (or in the app's settings)."
        )
        return 1
    if try_them:
        ok = await try_models(settings)
    else:
        print("Run 'cli check --try' to test that each model answers properly.")
    return 0 if ok else 1


async def cmd_generate(args: argparse.Namespace) -> int:
    llm_settings = SettingsStore().get().llm
    if args.fake:
        llm_settings.fake = True
    llm = make_llm_service(llm_settings)
    settings = WorldSettings(
        prompt=args.prompt or "resumed world",
        genre=args.genre,
        tone=args.tone,
        world_size=args.size,
        race_count=args.races,
        faction_count=args.factions,
        seed=args.seed,
    )
    registry = WorldRegistry(data_dir() / "worlds")
    if args.resume:
        world_id, store = args.resume, registry.open(args.resume)
        settings = WorldSettings.model_validate(store.get_meta("settings"))
    else:
        world_id, store = registry.create(args.prompt[:24])
        store.set_meta("name_hint", args.prompt[:60])
        store.set_meta("created_at", time.time())
    labels = dict(STEPS)
    started = time.time()

    def progress(step: str, status: str, message: str = "") -> None:
        if status == "running":
            print(
                f"[{time.time() - started:6.0f}s] {labels.get(step, step)}...",
                flush=True,
            )

    print(f"World id: {world_id}")
    try:
        await WorldGenerator(llm, store, settings, on_progress=progress).run()
    except Exception as exc:
        print(
            f"\nGeneration stopped: {exc}\nResume with: python -m app.cli generate --resume {world_id}"
        )
        return 1
    finally:
        await llm.aclose()
    print(f"Done in {time.time() - started:.0f}s.\n")
    show(store)
    return 0


def show(store: WorldStore) -> None:
    ov = store.get_meta("overview") or {}
    print(f"== {ov.get('name', '?')} ==\n{ov.get('tagline', '')}\n")
    for kind in ("race", "class", "region", "faction", "settlement", "poi", "npc"):
        names = [e["name"] for e in store.list_entities(kind)]
        label = {"class": "Classes", "poi": "Points of interest", "npc": "NPCs"}.get(
            kind, kind.title() + "s"
        )
        print(f"{label} ({len(names)}): {', '.join(names)}")
    size = store.get_meta("map_size")
    if size:
        grid = {(h["col"], h["row"]): h for h in store.load_map()["hexes"]}
        print("\nMap (S settlement, P point of interest, = road):")
        for r in range(size["rows"]):
            line = " " if r % 2 else ""
            for c in range(size["cols"]):
                h = grid[(c, r)]
                f = h["feature_id"] or ""
                glyph = (
                    "S"
                    if f.startswith("settlement:")
                    else "P"
                    if f
                    else "="
                    if h["road"]
                    else GLYPH[h["terrain"]]
                )
                line += glyph + " "
            print(line)
    opening = store.get_meta("opening")
    if opening:
        print(f"\n{opening['title']}\n\n{opening['narration']}")


def main(argv: list[str] | None = None) -> int:
    # Windows consoles may not support every character a model writes.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="check the LM Studio connection")
    p.add_argument("--fake", action="store_true")
    p.add_argument(
        "--try",
        dest="try_them",
        action="store_true",
        help="also ask each model for a test answer",
    )
    p = sub.add_parser("generate", help="generate a world")
    p.add_argument("prompt", nargs="?", default="", help="your pitch for the world")
    p.add_argument("--size", choices=["small", "medium", "large", "huge", "epic"], default="small")
    p.add_argument("--genre", default="high fantasy")
    p.add_argument("--tone", default="adventurous")
    p.add_argument("--races", type=int, default=None, help="peoples (default: by world size)")
    p.add_argument("--factions", type=int, default=None, help="factions (default: by world size)")
    p.add_argument("--seed", type=int)
    p.add_argument("--resume", metavar="WORLD_ID", help="continue a failed generation")
    p.add_argument("--fake", action="store_true")
    p = sub.add_parser("show", help="print a world")
    p.add_argument("world_id")
    sub.add_parser("list", help="list worlds")
    args = parser.parse_args(argv)

    if args.cmd == "check":
        return asyncio.run(cmd_check(args.fake, args.try_them))
    if args.cmd == "generate":
        if not args.prompt and not args.resume:
            parser.error("generate needs a prompt (or --resume WORLD_ID)")
        return asyncio.run(cmd_generate(args))
    registry = WorldRegistry(data_dir() / "worlds")
    if args.cmd == "show":
        if not registry.exists(args.world_id):
            print("No such world")
            return 1
        show(registry.open(args.world_id))
        return 0
    for w in registry.list():
        print(f"{w['id']:40} {w['status']:10} {w['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
