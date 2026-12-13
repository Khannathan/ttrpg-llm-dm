# TTRPG LLM DM

**Vesperfall playtest** · [Controls, loot and co-op guide](docs/Vesperfall.md)

On Windows, extract this branch and run **Vesperfall-Demo.bat**, then click **Play Vesperfall**. The demo uses its own saves and works without LM Studio. Use **start.bat** for your real DM. The district opens from Play at the starting hex.

A local, text-first tabletop RPG run entirely by language models on your own PC through
[LM Studio](https://lmstudio.ai). Describe a world; the game builds it (history, peoples,
classes, factions, regions, towns, NPCs, a hex map and a lore codex), then an AI Dungeon
Master runs your adventure in it.

> **Status:** a persistent co-op world for up to 4 friends, with card-battler fights,
> loot, grind spots, RuneScape-style skills and an AI DM for the story. It is being
> reworked for that direction (plan: https://claude.ai/artifact/GWiCAageenABMS7vqdLoPE);
> almost everything has only been tested with the built-in stand-in model so far.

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
installs dependencies, then starts the server and opens the game in your browser at
`http://127.0.0.1:8000`. Keep the window open while you play.

In the game:
- **Settings** checks the LM Studio connection and lets you pick each model from the
  ones you've downloaded.
- **Create** is the world wizard. Steps tick off live while the model works; you can
  leave the page and come back.
- A world opens on **Play**. Pick your hero and the DM reads the opening scene. Type
  what you do; the DM answers. When an outcome is uncertain the DM names a check
  ("Stealth, DC 15") and you press **Roll the d20**: the game rolls it with your bonus
  and the DM narrates success or failure. When a fight breaks out it's a card fight: each round
  you draw a hand from your deck (built from your class, abilities and gear), spend your
  Actions playing cards, and see what each foe means to do next; the DM tells the aftermath.
  Losing a fight leaves you at 1 HP and robbed of half your gold, not dead. **Take a long
  rest** heals you and passes a day. Codex entries for people and places appear as the
  story reaches them.
- **Your pack** holds your gear. New heroes start with the kit of their calling (a
  fighter gets mail, sword and shield; a mage a staff and dagger) plus a healing potion.
  Wear and wield gear to change the cards in your deck, and drink potions (in a fight,
  from your belt). The DM can hand you things it describes ("your grandmother's knife"), and
  beaten foes drop gold and sometimes gear; the game decides what each item actually does.
- **Look for a companion** in any settlement. The DM writes someone who lives there, from
  the world's own peoples and classes, with a goal of their own, things they approve of
  and things they can't stand. Invite them along, or ask around for someone else. A
  companion fights beside you (the game runs their turns, and they drink their own
  potions), speaks up in the story, and their approval moves with what you do. Keep
  crossing them and they'll warn you; push further and they leave.
- **Backups**: the world is shared, so there is no rewind. The game backs the world up
  every 10 minutes and once a day, and the host can turn the whole world back from the
  host tools if something goes wrong (everyone goes back together).
- **Your standing** shows how towns, factions and people see you, and why. What you do
  in a scene moves it, and word spreads to someone's faction and home town. Towns that
  like you sell for less and buy for more; at worst their shops refuse you and no one will
  join you.
- **Visit the shop** in any settlement: buy and sell at half price. Bigger towns stock more
  (only cities sell plate), and in towns and cities you can ask about special wares: rare,
  named pieces with a story. Stock changes every week of game time.
- The **Map**: drag to pan, scroll or +/- to zoom, click a hex for
  details. Fog covers what your party hasn't explored (a checkbox reveals it all). Once
  you're playing, click a hex you've seen to get the route and days on foot, then
  **Travel here**. Roads are fast and safe; dangerous regions can bring an ambush on the
  way. Travelling clears the fog around your path.
  **Story** has the premise, opening scene and history.
- **Codex** is the lore wiki. Write your own entries, edit any entry (earlier versions
  are kept, so you can restore them), or ask the AI to expand an entry or write a new one.
  AI text is always a draft you accept, edit or discard; it uses the DM model.
- **Characters** creates your hero from the world's own peoples and classes: standard
  array, point buy, or 4d6 rolled by the game; alignment, skills, and an optional AI
  backstory rooted in the lore. The game computes the sheet (HP, AC, saves, skills).

The built UI is committed in `frontend/dist`, so you don't need Node.js to play.

From a terminal you can also use **`cli.bat`**:

```bat
cli check                                   :: is LM Studio up, and are the models found?
cli check --try                             :: ...and does each model answer properly?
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

## Play with friends

Friends play in your worlds from their own browsers. Your PC runs everything (the game
and LM Studio); they need neither. When your PC is off, the world sleeps.

1. Install [Tailscale](https://tailscale.com/download) on your PC and sign in. Each friend
   installs it too, and you invite them to your tailnet from the Tailscale admin page
   (or share this one machine with them).
2. Start the game with **`host.bat`** instead of `start.bat`. It prints the address your
   friends use, such as `http://100.101.102.103:8000`.
3. Open a world, go to its **Players** tab and press **Make an invite code**. Send the
   code, or the join link next to it. Each code works once and lasts 7 days.
4. Your friend opens the link, picks a name and password, and makes a hero.

On your own PC you're the **host** and never need to log in. Only the host can create,
edit, export or delete worlds, change settings, invite people, and restore backups.
Players can make heroes, play, and add to the codex (and edit what they wrote).

Up to 4 people can be online at once, you included. **Settings → Playing with friends**
changes that, and has an experimental switch to lift the limit for testing (every extra
player makes the DM slower). Only this PC and Tailscale addresses can reach the game,
even though `host.bat` listens on every network; a setting lets in your home network too.
While the DM answers someone, everyone sees "The DM is answering Mira…". Each adventure
gets one answer at a time; different adventures can be answered side by side if you raise
**Settings → DM answers written at once** (press **Measure** first to see if your card is
faster that way, and set LM Studio's *Max Concurrent Predictions* for the DM model at least
as high). Requests are served first come, first served, so nobody's turn gets skipped.

Each hero has their own adventure in the shared world: their own story log, position and
fog of war, quests, companions and standing with every town, faction and NPC. The map,
codex, NPCs, shops and the world's clock and news are everyone's. **Play another hero**
in the Play sidebar switches between your heroes; each picks up where they left off.

**Time runs in real time:** one game day for every hour of real time, while the server is
running and someone is in the world (it sleeps otherwise). Each new day the world takes
its turn: wars, sieges, prices, news. A long rest is once per game day; two short rests a
day. Journeys don't move the clock. **Pass time** still skips days, but only when nobody
else is in the world.

**Parties.** Heroes on the same map tile see each other under **Here with you** in the
Play sidebar and can **Invite** each other. A party is up to four, players' heroes and AI
companions together (one player with three companions is fine). A party shares one story:
the leader's. Everyone sees the same log and the same DM, and travels together; the leader
picks where to go (anyone may while the leader is away). When more than one of you is
playing, what each of you says waits for the others (45 seconds, changeable in Settings,
or press **Don't wait**), then the DM answers everyone in one scene and names who rolls any
check. **Table talk** sends a word to the party without asking the DM. XP, quest rewards
and rests count for everyone. **Leave the party** takes your hero back to their own story,
standing where the party stood, with what the party explored added to your map; when the
leader leaves, the party breaks up. Other heroes show on your map as small markers on
tiles you've explored. **Fighting together:** every player plays their own hand at the same time, then the foes
act; the foes are sized for the whole party. With friends in the fight each round has a
timer (60 seconds, in Settings); when it runs out, the game finishes the turn for whoever is
still choosing. A hero whose player is away is played by the game until they're back. The
DM sums up each round in a line or two. After a win the gold is split evenly, and every
hero rolls their own loot.

**Skills.** Twelve trades, trained by doing and separate from spells and abilities:
Mining, Woodcutting, Fishing, Herbalism and Hunting (gathering); Smithing, Cooking, Crafting,
Alchemy and Woodworking (making); Agility and Thieving. Each goes to level 99
on a classic MMO curve. Open **Skills** in the Play sidebar to see what can be trained on
your tile (the map shows it too, under **To train here**), pick a task and how long (up to
30 minutes), and the game keeps at it while you play: a try every few seconds, better odds
as you level, richer spots in more dangerous regions. Training stops when the time is up,
your pack (28 stacks) is full, you travel, a fight starts, or you leave the game; there's
no training while logged out. Thieving pays in gold, but getting caught costs standing in
that town. Agility makes rough country quicker to cross. Every settlement has a **bank**,
one vault per player shared by all your heroes in that world. Skills never change fight
numbers; what you gather will become gear, food and potions. Each world names its own ores,
woods, fish, herbs and beasts; worlds made earlier can get theirs from the host's **Name
this world's materials** button.

**Making.** Under **Make** in the Skills panel: smelt ore into bars and forge weapons
and armour (Smithing), carve bows, staves and shields from logs (Woodworking), work hides
into leather armour and bars into rings (Crafting), cook fish into food that heals
(Cooking) and brew healing potions from herbs (Alchemy). Cooking needs only a fire, so it
works anywhere; the rest need a settlement's anvil or workbench. The material's tier sets
the level needed and the quality: crafted gear is common from the first two tiers,
uncommon (+1) from the middle two and rare (+2) from the top two, the same as shop and loot
gear, never better. Fish can burn. Each settlement posts **jobs** every game day ("bring
the smith 10 iron bars"): the first hero to hand in the goods gets the gold, skill XP and a
little standing with the town. Towns and cities have a craft guild that posts an extra,
bigger job and pays a quarter more.

**Trading.** Heroes of different players on the same tile can **Trade** (in the Play
sidebar, next to their name). Each side puts up items from their pack and gold; when both
accept, the swap happens at once. Changing either side clears both acceptances, worn gear
has to come off first, and an untouched trade lapses after ten minutes.

**Host tools** (the Players tab): who's here, **Send home** (logs a player out; **Remove**
also takes them out of the world), and **Backups and undo**. While anyone is in a world the
game backs it up every 10 minutes (the last hour is kept) and once a day (from each start
of the server, the last 14 kept). Going back moves everyone: their screens reload at that
moment, and the present is saved first. The player cap and the experimental "no limit" are
in Settings. In the world's Edit tab you can rename its skills and change how fast they train.

See the [multiplayer plan](https://claude.ai/artifact/RYryDWpkcuam2b9jUv9CTR).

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
| `ruleset` | `5e_like` (the one base ruleset; add-ons sit on top) |
| `npcs_per_settlement` | 1–4 |
| `notes` | Anything the world must include or avoid |
| `seed` | Fixes the map layout |
| `skills` | `standard` (the twelve) or `generated` (the AI renames the twelve to fit the world) |
| `skill_pace` | Multiplies skill XP (1 = about 64 hours of training to reach 99) |

## If the model's replies fail

Errors like "The model failed to produce valid RaceList" mean the model's reply couldn't
be read. Every raw reply is saved in `data/logs/llm-replies.jsonl`, which is the file to
look at (or send along) when that happens. `cli check --try` asks each model for a small
test answer and says whether it worked.

Gemma 4 can think before it answers, and in the first real test thinking used about 87%
of all the tokens the models wrote. So thinking is **off** by default for both models
(Settings, "Thinking before answering"; or `reasoning` in `data/settings.json`: `off`,
`low`, `medium`, `high`, `on` or `auto` for LM Studio's default). With a setting other than
`auto`, the game talks to LM Studio's own chat API, the one that honours it; if the model
refuses the setting, the game falls back to LM Studio's default and notes it in the log.

The game also looks for the answer in LM Studio's separate reasoning field, gives the
model more room when it runs out of tokens, and retries without LM Studio's JSON
constraint if a reply comes back empty. If replies still fail:

- Raise `max_tokens` and `context_length` for that model in `data/settings.json`, for
  example 8192 and 16384, if your VRAM allows the longer context.

## Development

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
TTRPG_FAKE_LLM=1 TTRPG_FAKE_DELAY=1 uvicorn app.main:app --reload   # slow fake model

cd frontend
npm install
npm run dev      # UI with hot reload on :5173, talks to the server on :8000
npm test
npm run build    # then commit frontend/dist
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together and the
roadmap.
