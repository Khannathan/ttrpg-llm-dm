# TTRPG LLM DM

A local, text-first tabletop RPG run entirely by language models on your own PC through
[LM Studio](https://lmstudio.ai). Describe a world; the game builds it (history, peoples,
classes, factions, regions, towns, NPCs, a hex map and a lore codex), then an AI Dungeon
Master runs your adventure in it.

> **Status:** stage 1 of version 1: the backend and world generation. The browser UI
> arrives in stage 2. Until then you can generate and inspect worlds from the command line
> or the API page at `http://127.0.0.1:8000/docs`.

## Requirements

- Windows 10 or 11 (Linux and macOS work too)
- [Python 3.11+](https://www.python.org/downloads/) (tick "Add python.exe to PATH")
- LM Studio with two models downloaded:
  - **World building:** Gemma 4 26B A4B
  - **Dungeon Master:** Gemma 4 12B

With 8 GB of VRAM only one of these fits at a time, so the game loads the model it needs
and unloads the other one automatically. The first request after a swap takes a little
longer while the model loads.

## Set up LM Studio

1. Download both models in LM Studio.
2. Open the **Developer** tab and start the server (default `http://localhost:1234`).
3. That's it. You don't need to load a model yourself; the game does it.

## Run it

Double-click **`start.bat`**. The first run creates a Python environment in `.venv` and
installs dependencies, then starts the server and opens the API page.

From a terminal you can also use **`cli.bat`**:

```bat
cli check                                   :: is LM Studio up, and are the models found?
cli generate "a drowned empire ruled by pirate queens" --size small
cli list                                    :: your worlds
cli show <world-id>                         :: summary, ASCII hex map and the opening scene
```

`cli check` prints the exact model keys LM Studio reports. If yours differ from the
defaults, put them in `data/settings.json` (created on first run) or send them to
`PUT /api/settings`. Names are matched loosely, so `gemma-4-12b` finds
`google/gemma-4-12b-it`.

A small world takes about a dozen model calls. On an RX 6600 expect several minutes; a
large world takes longer. If generation stops (LM Studio closed, a bad reply), resume it
and the finished steps are kept: `cli generate --resume <world-id>` or
`POST /api/worlds/<id>/resume`.

Add `--fake` to any CLI command (or set `TTRPG_FAKE_LLM=1`) to use a built-in stand-in
model that needs no LM Studio. Its worlds are gibberish, but every feature works.

## World settings

| Setting | Options |
|---|---|
| `prompt` | Your pitch for the world, in your own words |
| `genre`, `tone` | Free text, e.g. "dark fantasy", "grim" |
| `magic_level` | none, low, medium, high |
| `tech_level` | stone age … futuristic |
| `world_size` | small, medium, large (map size and number of regions, towns and sites) |
| `race_count`, `faction_count` | 1–10 each |
| `content_rating` | family, teen, mature |
| `ruleset` | `5e_like`, `homebrew` (simplified), `narrative` (light dice) |
| `npcs_per_settlement` | 1–4 |
| `notes` | Anything the world must include or avoid |
| `seed` | Fixes the map layout |

## Development

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
uvicorn app.main:app --reload
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together and the
roadmap.
