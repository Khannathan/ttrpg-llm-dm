# Architecture

## Principle: code owns the numbers, the LLM owns the story

The models invent names, descriptions, motives and narration. Everything that must stay
consistent (dice, HP, stats, gold, reputation, map geometry, which entity points at
which) is decided or checked by code. Small local models are good storytellers and
unreliable bookkeepers; this split plays to that.

## Layout

```
backend/app/
  config.py            settings (data/settings.json): LM Studio URL, two model profiles
  domain.py            shared vocabulary: abilities, alignments, rulesets, clamped ints
  llm/
    client.py          LM Studio HTTP client (OpenAI-compatible chat + native model REST API)
    models.py          ModelManager: keeps exactly one of our models loaded (8 GB VRAM)
    structured.py      JSON-schema output, tolerant parsing, validation, retry with feedback
    fake.py            schema-driven fake model for tests and offline demos
  storage/world_store.py   one SQLite file per world + the registry of worlds
  worldgen/
    settings.py        the creation wizard's options
    schemas.py         what each LLM step must return (Pydantic, sent as JSON schema)
    prompts.py         short prompts + compact "established so far" briefs
    pipeline.py        the generation steps, name matching, resumability
    hexmap.py          procedural hex map from the LLM's regions/places
    codex.py           entities -> lore codex entries
  rules/               dice engine, character sheet math, items (rules/items.py)
  play/
    dm.py              the DM's prompt, context builder, reply schema, rolling summary
    cards/             card fights, the only kind of fight: see "Card fights"
    tactics.py         foe specials picked from a foe's words, and morale
    travel.py          routes over the stored map, days on the road, encounters, fog reveal
    narrate.py         lines the game writes itself: return trips, ordinary fight endings
    board.py           each settlement's notice board: code-made bounties, deliveries, errands
    companion.py       AI companions: the DM drafts them, code builds the sheet, approval and leaving
    shop.py            settlement shops: stock by size, weekly restock, buy/sell, AI-written specials
    session.py         the play loop: act, roll, fight, travel, rest, gear, trade; codex discovery
  skills/
    catalog.py         the 12 skill templates, XP curve, tiers, materials, per-world names
    spots.py           where each skill can be trained, computed from the map (nothing stored)
    training.py        timed training on the hero's sheet: start, advance, stop
    bank.py            one vault per player per world
    service.py         settle + story log lines; the ticker's tick_world
  jobs.py              background jobs with per-step progress for the UI
  api/                 FastAPI routes (system, worlds, lore, characters, play)
  cli.py               command-line tools
frontend/                React + TypeScript (Vite), built into frontend/dist and served at /
  src/api.ts           typed API calls
  src/hex.ts           hex geometry (same odd-r layout as the backend)
  src/components/HexMap.tsx   SVG map: pan/zoom, fog, borders, coast, roads, places
  src/pages/           world list, creation wizard, world view (map/story/codex), settings
```

## UI

A hash-routed single page (`#/`, `#/new`, `#/world/<id>/play|map|story|codex|characters`, `#/settings`)
so the server only serves `index.html` and `/assets`. The map is one SVG: terrain polygons,
pen-stroke terrain marks, region borders and coastlines merged into single paths, roads,
region labels at each region's centroid, and place glyphs. Static layers are memoised so
panning only changes one transform. Fog of war comes from the world's `revealed` hexes
(radius 4 around the start, then 2 around every hex you travel through and 3 around
where you stop). Model text is
rendered with a tiny markdown renderer that builds React elements, never raw HTML.

## LM Studio

- Generation goes to `/v1/chat/completions` with `response_format: json_schema`, so
  LM Studio constrains decoding to the schema. Schemas are inlined (no `$ref`) and strict.
- Replies are still parsed defensively (code fences, chatter, `<think>` blocks), then
  validated. Numbers out of range are clamped instead of rejected; enum text like
  "Lawful-Good" is normalised. If validation still fails, the model gets its reply back
  with the errors and tries again at a lower temperature (3 tries by default).
- Model swapping uses `/api/v1/models`, `/api/v1/models/load` and `/unload`. Older
  LM Studio builds without those endpoints fall back to LM Studio's own just-in-time
  loading. `manage_models: false` in settings turns swapping off.
- One GPU means one generation at a time: the service holds a lock around each call.
- **Two machines** (`two_machines`, for LM Studio's LM Link or two GPUs): each role gets
  its own queue (`LMStudioService.gate`), loading a model never unloads the other, and
  the two models answer at the same time. Background work goes to the world model
  (`side_role`): the campaign journal, and card pictures as soon as the world model is
  free, so world creation and the editor never hold up play.
- **Thinking.** Each model profile has `reasoning` (`off` by default). Anything but
  `auto` sends the request to LM Studio's native `/api/v1/chat`, which takes `reasoning`
  (the OpenAI-compatible endpoint ignores thinking switches). That endpoint has no
  schema option, so a compact sketch of the answer (`answer_shape`: field names, types,
  enum values and one-line notes, optional fields marked) goes at the end of the system
  prompt, and the reply is validated as usual. The sketch is about 60% the size of the
  JSON schema, and because the system prompt is the same from turn to turn LM Studio can
  reuse it from its prompt cache instead of reading it again.
  A model that refuses the setting falls back to `/v1/chat/completions` for the session.
- Every raw reply goes to `data/logs/llm-replies.jsonl` with its endpoint, token usage
  and timings.

## World generation

Peoples and classes: the model invents names, cultures, roles and signature features, and
picks each people's two best abilities and each class's role and key ability. The numbers
come from tested templates in `app/rules/templates.py`: +2/+1 ability bonuses and speed by
size; hit die, armor training and saves by class role.

LLM steps, each saved the moment it finishes so a failure can be resumed:

1. overview (name, premise, themes, history eras, pantheon, calendar)
2. races  3. classes  4. regions (biome + compass location)  5. factions
6. settlements  7. points of interest  8. opening (starting town, narration, hooks,
   legends)  9. NPCs of the starting town only  10. materials (six tiers each of metals,
   woods, fish, herbs and beasts, plus the twelve skills' names when the world's `skills`
   setting is "generated")

   Every other settlement is marked `npcs_pending`; `app/worldgen/people.py` writes its
   people with the DM model the first time a hero arrives or acts there (one call, locked
   per town; a failure leaves it pending for next time). Races carry 3-4 `sample_names`,
   and `app/worldgen/names.py` cuts them into syllables to make fresh names in that style;
   the NPC and companion prompts pick from those, so names don't repeat. Class features
   are 2-3 one-line features (`Feature`, under ~120 characters); the class's abilities
   carry the detail.

Each step's prompt includes only a compact brief of earlier results, so it fits an 8k
context. Code steps follow:

- **assemble:** writes entities and resolves every name reference (an NPC's race, a
  settlement's region) to an id with a fuzzy matcher, falling back to a sensible choice
  when the model invents a name. Faction leaders become NPCs. Class hit dice snap to
  d6/d8/d10/d12.
- **map:** pointy-top hexes in odd-r offset coordinates. Fractal value noise for
  elevation with ocean at the edges, regions grown from seeds placed by their compass hint,
  terrain from each region's biome and elevation, settlements scored onto good land
  (coasts, plains; fortresses on hills), sites a little away from the region's heart, and
  roads routed by A* over a minimum spanning tree of settlements. Same seed, same map.
- **codex:** markdown entries for the wiki. NPC secrets never enter the codex. Far-off
  NPCs and sites start undiscovered.

## Codex editing

- Player entries are stored with `source = player`; accepted AI text with `source = expanded`.
- Every edit stores the replaced version in `lore_revisions`, so any change (including an
  accepted AI draft) can be restored. Restoring is itself an edit, so it can be undone too.
- Entries the world was created with can be edited but not deleted, since map places and
  NPCs point at them.
- AI drafts (`/lore/{id}/expand`, `/lore/draft`) are never saved by the server: the UI
  shows them and saves only what the player accepts. They use the DM model, which is the
  one loaded during play, and get the world brief plus every codex entry whose title the
  text mentions, so new lore builds on existing facts.
- Every add, edit, restore and delete goes into the `events` log for later rewind.

## Rules engine and characters

- `app/rules/dice.py` parses `NdS[kh|klN][+M]` and does d20 advantage/disadvantage with
  the system RNG. Every roll returns the individual dice so the UI can show them.
- `app/rules/character.py` validates ability methods (standard array, 27-point buy,
  4d6-keep-3) and computes the level 1 sheet: racial bonuses (capped at 20), modifiers,
  HP = hit die + CON, unarmored AC = 10 + DEX, proficiency +2, saves from the class,
  18 skills with 3 proficiencies, passive perception, the race's traits and the class's
  first feature.
- **Player-made classes** (`app/characters/homebrew.py`): on the class step the player
  can choose "Create your own class". They describe an idea; the DM model drafts a class
  in the world builder's `CharClass` shape (`POST classes/draft`, nothing saved), the
  player edits any field, and `POST classes` saves it through the editor's `clean`, so
  the role's template sets hit die, armor and saves exactly as for the world's classes
  and a codex entry is written. Spells and abilities come later from the balance
  templates (`powers.py`), so written features are story, not numbers. The class is
  marked `created_by: "player"`: later heroes can pick it, companions never do.
- **Ability book** (`app/characters/book.py`, `app/api/classes.py`, `AbilityBook.tsx`):
  every spell and ability of a class, locked ones too, with the numbers the game would
  use (for a reference hero of that level with 16 in the key ability). Shown on the
  character sheet and on a class in the Edit tab; "Write them now" generates a class's
  list before any hero is made. "Review and tweak" edits the list: name, flavour, level,
  effect, tier, area, condition, add or remove, or ask the DM for a new list. `check`
  holds tweaks to the generator's curve (tier cap per level, an at-will attack at level
  1, a level 1 spell for full casters, stun only from tier 2, conditions only on damage,
  12 at most) and the code still sets every number. Saving logs an editor edit (so it
  can be undone) and refreshes every hero and companion of the class; it's refused
  mid-fight.
- **Subclasses** (`app/characters/subclass.py`): at level 3 (`SUBCLASS_LEVEL`) the Play
  sidebar offers "Choose your subclass". The hero follows a path another hero of the class
  already made, or describes an idea and the DM model drafts one (`SubclassDraft`: name,
  description, two features, three abilities); the player edits it and takes it up. Kind
  `subclass` entities carry `class_id`, features and `abilities` built on the class's
  balance curve (levels 3-10, tier caps, stun from tier 2; strict for the player's
  edits, clamped for the model's draft) with `sub-` ids. A hero keeps `subclass: {id,
  name}`; `powers.progression_of` merges its abilities into the class's, so level-ups,
  rests and the ability book all see them. Features arrive at once, abilities by level;
  slots and points don't change. Subclasses are editable in the Edit tab, get a codex
  entry, and show in the ability book (so other heroes can preview them). API: GET/POST
  play/subclass, POST play/subclass/draft.
  Companions take one too (`companion_pick`, `companion_path`): when they reach level 3
  (or join at 3+) they follow an existing path of their class, preferring one nobody in
  the party walks, with no model call. If their class has none, they're marked
  `subclass_pending` and at the next long rest the DM drafts a path from their
  personality and goal (`created_by: "companion"`); a failed draft just tries again at
  the following rest.
- **Technique pools** (`abilities.POOL_ROLES`): weapon-using classes have a named pool
  their techniques spend from (class field `resource_name`, written by the model or the
  player; blank means Grit, Edge or Focus by role). One point per tier; martial and
  skirmisher pools hold level + 1, hybrids (who also cast) (level + 3) // 2. Kept in
  `resources.pool` `{name, points, max}`, carried between fights, refilled by a short
  rest (POST play/short-rest: twice a day, each of the party heals a hit die + CON, no
  model call; spells wait for a long rest) or a long rest. A level-up adds the gain to
  what's left. Saves from before pools get a full one on their next action; a technique
  on a sheet without a pool falls back to once per fight. `tests/test_balance.py` checks
  that an empty pool still wins ordinary fights and a full one pays off against a boss.
- Rolled abilities are rolled by the server and stored under a roll id; a character
  using `method = roll` must use exactly those values, and each roll can be used once.
- Characters live in the `characters` table with an `owner` (`player` now; `ai` for
  companions, other players later), their sheet, location (the starting town), empty
  inventory, and an `image_path` slot for portraits.

## Play

Every action follows one shape: code settles anything with a number in it, then the DM
(the "dm" model profile) is told what happened and writes the scene. Each reply is a
`DMTurn` JSON object: narration, then only what applies: a check (skill or ability,
DC 5-25, advantage/disadvantage), `start_combat` + enemies (name, threat tier, count),
items found (name and description), reputation changes, people named, a quest offer or
progress, and 2 suggestions. Everything but the narration may be left out, and lists
that run long are cut rather than retried (`Lenient`). The game fills in the rest: a
found item's kind from its name (`items.guess_base`), a foe's attack, range and look from
the region's own foes when the name matches (`session.foe_specs`), a third action chip
from its own records (an active quest's place, or someone who lives here), and codex
discoveries by scanning the narration for known names.

- **Checks.** The check waits in `play.pending_check`. `POST /play/roll` rolls d20 + the
  character's skill bonus, logs the roll, and asks the DM to narrate exactly that success
  or failure (it can't ask for another check in the same reply).
- **Combat** is a card fight (`play/cards/`, see "Card fights"; the classic dice fights of
  V1/V2 were removed in the card power stage 7) and never calls the model mid-fight. The
  DM picks threat tiers; the code sizes the foes for the party. Victory gives XP; defeat leaves the hero at 1 HP and takes half
  their gold (or, with one-life permadeath, kills them and ends the story); fleeing is a d20 + Athletics/Acrobatics roll against 10 + 2 per extra foe.
  The DM narrates the aftermath only when the fight mattered: an elite or boss foe, a
  surrender, a permadeath, or a fight tied to an active quest (its marker hex, or a foe
  its text names). An ordinary fight ends with a stock line (`play/narrate.py`, by foe
  kind and outcome) and no model call.
- **Travel** (`play/travel.py`) routes with A* over the stored hexes (roads cost 0.5, plains
  1, mountains 6; 6 points a day). Each day on the road rolls for an encounter: 7% per
  point of region danger, one less on a road. An encounter stops the party there. Each
  region was generated with 2-4 foes of its own; the code picks the attackers and their
  number from those (by danger, then trimmed to the party's budget), starts the fight,
  and asks the DM only for a short `Scene` naming exactly those foes. Worlds made before
  regional foes fall back to the DM naming them. Without an ambush, the DM writes a short
  `Scene` only for the first arrival at a named place; a return trip (or a stop in open
  country, or a town that shuts its gates) is one line from `play/narrate.py`, with no
  model call. Places arrived at are kept in `play.visited` ("col,row"); older saves rebuild
  it from the travel log and the start hex.
- **Memory.** The prompt holds the rules, a world brief, the current place (its NPCs with
  their secrets marked DM-only, what's nearby), the character, the people met in play
  (from the game's records), the campaign journal, and the recent log from the last 8
  story lines (player, DM, companions, camp, table talk) on. A fight reaches the DM as its
  start and end lines only; codex notices not at all (`dm.worth_telling`). Once more than
  14 story lines are past the journal, the model writes 2-4 sentences about just the
  older new events, which are appended to the journal (meta `summary`); when the notes
  pass 1,800 characters they are condensed into one summary. The journal is written after
  the turn has been answered (`session.journal_later`), so nobody waits for it.
- **Discovery.** Entity names the DM uses (or that appear in its narration) mark their codex
  entries discovered; places on a travelled path and regions crossed are discovered too.

State: meta `play` (character, turn, mode, pending check, combat, suggestions), `party`,
`clock` (day), `summary`, and the `messages` table the Play screen shows. Only one DM call
runs per world at a time; a second click gets a 409.

## Items and shops

Every item is a base type from `rules/items.py` (30 of them: weapons with a damage die and
properties, armor with base AC, DEX cap and training, shields, potions, everyday gear)
plus a rarity: uncommon adds +1, rare +2 to attack and damage or to AC, and adds to the
price. The model only ever supplies a name, the closest base type and a description.

- **Equipping** recomputes AC (armor + capped DEX + shield + magic) and checks the class's
  armor training; two-handed weapons and shields push each other off. The equipped
  weapon sets attack and damage (DEX for ranged and finesse when better). A caster keeps
  their spell attack if it beats the weapon in hand.
- **Starting kits** come from the class role and armor training, and are equipped on
  creation; heroes made before this stage get theirs when their adventure starts.
- **Where items come from:** the DM's `items_found` (at most 2 a turn, always common, and
  anything over 75 gp is refused so a generous DM can't give away plate), loot after a
  victory (chosen by code: each fallen foe may carry its weapon, matched from its attack,
  or a pouch find; bosses always carry something; rarity by tier), shops, and gold rolled
  by code per defeated foe. XP, gold and loot are settled before the DM writes a one-
  paragraph `Aftermath`, and stand even if that call fails.
- **Shops** (`play/shop.py`) are keyed to the settlement the party stands in. Stock comes
  from tier tables by settlement kind and is reseeded every 7 game days. Towns and cities
  can ask the DM model once a week for 2-3 named special wares, which become uncommon
  (sometimes rare in cities) items. Selling pays half price; sold gear goes on the shelf.
- **Potions** heal by their dice; in a fight, drinking one uses your turn.

## Companions

A companion is a character with `owner = "ai"` and a `companion` block: status
(candidate, active, left, parted), voice, goal, likes, dislikes, the line they joined
with, and approval from -100 to 100 (they start at 10). The party is `play.companions`,
a list, so version 2's three companions need no new storage; version 1 allows one.

- **Recruiting.** In a settlement, the DM model drafts a `CompanionDraft` (name, people,
  class, alignment, personality, voice, backstory, goal, 2-3 likes and dislikes, a pitch).
  Names are matched to the world's races and classes; the sheet is built by the same
  `build_sheet` as the player's (standard array, primary abilities first) at the player's
  level, with the starting kit of their class. Declining deletes the candidate.
- **Approval.** With a companion present, the DM replies with `PartyTurn`/`PartyOutcome`,
  which add `companion: {says, approval -3..3}`. The prompt gives the DM the companion's
  goal, likes, dislikes, alignment and current mood. Code multiplies approval by 3 and
  clamps it. At -40 or below they warn the player once (cleared after recovering past
  -25); at -75 or below they leave. Moods: devoted 60+, friendly 20+, neutral, uneasy -20,
  unhappy -40.
- **Combat.** Companions are party combatants with `controlled = "ai"`. On their turn code
  drinks a potion at 35% HP or less (taken from their pack after the fight), otherwise
  attacks the weakest foe. The encounter budget counts the whole party. If the hero falls
  but the companion wins, the hero is back on their feet at 1 HP. Victory XP goes to both;
  defeat leaves both at 1 HP. Long rests heal both.

## Reputation

`app/play/reputation.py` keeps two numbers for every NPC, faction and settlement, in the
`reputation` meta key: affinity (-100 to 100, how they feel about you) and notoriety (0 to
100, how much they've heard of you), plus the last 5 changes with day and reason.

- **Where standing starts.** A faction starts from its attitude to outsiders (hostile
  -35, wary -10, neutral 0, friendly 15); towns start at half their ruling faction's value,
  people at half their faction's.
- **What moves it.** `DMTurn` and `Outcome` carry `reputation: [{who, change -3..3,
  reason}]` (up to 3). Code matches the name, multiplies by 4, and lets word spread: half
  of a change to a person reaches their faction and home town, half of a change to a town
  reaches its rulers. Notoriety rises by 2 per point either way. Each change is posted in
  the story log and reveals that entry in the codex.
- **What it does.** A town's standing is its own affinity pulled 30% toward its rulers'.
  Shop prices scale from x0.75 (beloved) to x1.25 (hated), and selling the other way; at
  -60 shops refuse you, and at -30 no one in town will join you. The DM prompt gets a
  STANDING section (the town's view, its rulers', NPCs in the scene, your fame) and is told
  to play people accordingly, including guards in a hostile town.
- **Tiers.** revered 60+, trusted 30+, friendly 10+, neutral, unfriendly -10, hostile -30,
  hated -60. Fame: noticed 10+, well known 30+, famous 60+.

`GET /api/worlds/{id}/play/standing` lists every standing you have, for the Standing view.

## Saves and rewind

`app/play/saves.py` copies the whole world database (story, characters, codex,
standings, shops) into `data/worlds/<id>/saves/<save-id>.db` with SQLite's online backup,
so a copy is consistent even while the game runs. `saves/index.json` lists them with a
summary: day, place, hero, HP, the last DM text.

- **Manual saves** are named by the player and kept until deleted (50 at most).
- **Autosaves** are taken under the play lock just before each action the DM answers:
  saying something, a roll, a journey, a rest, starting over. They are named after the
  action ("“I pull the lever”"), and the last 30 are kept. Nothing is saved twice if no
  message was added since the last autosave.
- **Loading** (or rewinding) first autosaves the present, then copies the save over the
  live database and brings its tables up to date, so every load can be undone. Keeping an
  autosave turns it into a manual save.
- The story log offers "Rewind to here" on each thing you said that has an autosave.

Routes: `GET/POST /api/worlds/{id}/saves`, `POST .../saves/{save_id}/load`,
`PATCH .../saves/{save_id}` (rename), `DELETE .../saves/{save_id}`.

## Storage

`data/worlds/<world-id>/world.db` holds `meta`, `entities` (JSON per entity, with an empty
`image_path` column ready for image generation), `hexes`, `roads`, `lore` (with `source`:
generated / player / expanded, and `discovered`), `lore_revisions`, `characters`, the play
`messages`, and an append-only `events` log that
later stages use for turns, saves and rewind. Each world gets its own folder so save slots
and generated images can live beside the db.

## Roadmap

Version 1 stages, one pull request each:

1. **Backend + world generation** (done)
2. **React UI** (done): world creation wizard with live progress, hex map viewer (pan, zoom, fog of war), story and read-only codex, settings
3. **Lore codex editing** (done): write your own entries, edit any entry with history and restore, AI drafts to expand an entry or write a new one
4. **Character creation** (done): the world's playable peoples and classes, standard array / point buy / 4d6 rolled server-side, alignment grid, 3 skills, AI backstory draft, computed level 1 sheet
5. **Play with the AI DM** (done): DM chat with code-rolled skill checks, turn-based
   combat with initiative and HP, travel on the hex map with encounters and fog, long rests
6. **Inventory and shops** (done): code-set stats for AI-named gear, equipping, starting kits, loot and gold, potions, shops with weekly stock and special wares
7. **One AI companion** (done): recruited in town, with goals, alignment and opinions; approval that moves with your choices; warns, then leaves; fights beside you
8. **Reputation** (done): affinity and notoriety per NPC, faction and town, with
   word spreading; prices, refused trade, no recruits, and a DM briefed on how you're seen
9. **Save slots and rewind** (done): named saves, an autosave before every action, rewind from the story log, every load undoable

Version 2 stages (plan approved December 2026), one pull request each:

1. **Leveling up** (done; since spread over levels 1-50, see the card power build below): XP table to level 10 (`app/rules/leveling.py`), average or
   rolled hit points, proficiency by level, ability increases at 4 and 8 (a higher CON
   counts for every level), one generated class feature per level; companions level on
   their own and join at the player's level. All code, no model calls.
   - Speed and comfort (done): the DM's narration streams as it's written (play
     requests set `STREAM_SINK`; the model's JSON is read as it arrives and its
     `narration` field goes to `GET /play/live`, which the UI polls along with the
     messages the game has already settled, like a roll); the Play page loads the DM
     model on open (`POST /api/llm/warm`); a "previously" recap from the rolling summary;
     suggestion chips worded as actions; dice faces and modifiers in rolls and combat.
2. **Abilities and spells** (done): each class's list (6-12 abilities, levels 1-10) is
   written by the DM model the first time a hero of that class is made, and kept on the
   class (`app/characters/powers.py`). The model picks name, flavour, level, an effect
   template (attack, blast, heal, shield, strike, utility), a tier and area;
   `app/rules/abilities.py` makes it legal (tiers capped by level, an at-will option,
   a 1st-tier spell for full casters) and sets every number. Costs by ruleset: slots
   (5e table; hybrids as half casters), points (slot tiers summed), or uses per rest;
   techniques spend the class's pool (see Technique pools above). Usable in fights (`use_power`, companions
   heal the wounded and spend big spells on big fights) and outside them (heals in code,
   the rest narrated by the DM with the cost paid). Long rests restore everything.
3. **Deeper combat** (done): seven conditions (poisoned, frightened, blinded,
   restrained, prone, stunned, burning) with advantage/disadvantage, saves and durations
   (`app/play/tactics.py`); a front line and a back line (melee must charge, at
   disadvantage, to reach archers while the front holds); enemy specials chosen from the
   foe's own words (an active blast, web, roar, flash or daze that recharges on a 5-6, or
   a venom, knockdown or fire rider on hits); morale (foes flee or surrender when half are
   gone or their leader falls; fled foes give half XP, the DM handles the surrendered);
   bosses enrage below half HP; abilities can carry a condition. Weapon roles (martial,
   skirmisher, hybrid) swing twice from level 5. Foes scale with level (HP, damage,
   attack, AC) and cost more budget as they do. Difficulty (story 0.7x, normal, hard
   1.35x budget) and one-life permadeath are chosen when an adventure begins.
   `tests/balance.py` plays a lone hero of each role through typical fights with the
   companion AI; `tests/test_balance.py` keeps ordinary fights winnable and a lone boss
   dangerous.
4. **Quests and quest log** (done): the DM's turn can carry a `quest_offer` (title,
   giver, 1-3 steps, size) and `quest_updates` (quest title, step number, step_done /
   completed / failed); `app/play/quests.py` does the rest. Offers wait in the quest log
   (meta `quests`) until the player accepts or declines, with no model call; up to 4 run at
   once and the DM sees them as ACTIVE QUESTS. The reward is code: 75/150/300 XP and
   15/40/100 gold per level for small/medium/large, shared XP for companions, and the giver
   warms to you. People the DM names for the first time (`new_people`) become NPC
   entities with a codex entry (source `play`), so quest givers can be matched and
   remembered. A new story clears the log; met NPCs stay in the world.
   **Quest markers**: an offer may name `where` the work is; `quests.locate` matches it to
   a town, place or region (a region's marker sits on its hex nearest the middle), else
   the marker falls back to where the giver lives (an NPC's town, a faction's seat).
   Quests on offer or under way show as flags on the map (`markers`, in GET map as
   `quests`; pale for offers, brass when under way), on unexplored hexes too, and in the
   hex details. The quest log says where each is marked, links to the map opened on that
   hex (`#/world/<id>/map/<col>,<row>`), and lets the player move or remove the marker
   (POST play/quests/{id}/marker, no model call). The DM's quest brief says where.
   **Typed steps** (speed-up work): each step has a kind (`go`, `defeat`, `deliver`,
   `speak`, `other`) and a target. `quests.make_step` pins go/defeat to a place (hex, or a
   whole region) and deliver/speak to an NPC; whatever can't be pinned becomes `other`.
   `quests.track` ticks them: "arrive" after travel, "victory" after a won fight at that
   hex/region, "speak" when the player's words name the person while in their settlement
   (a delivery also takes the parcel from the pack). The brief marks those "(game
   tracks)", and the DM reports only the rest. **Notice board** (`play/board.py`, GET
   play/board, POST play/board/{job_id}): each settlement posts 1-3 code-made jobs a game
   day, seeded and the same for everyone: bounties on the region's foes at one of its
   sites (then tell the giver), sealed-parcel deliveries to someone in a nearby town, and
   errands scouting a rival faction's home region. Taking one makes an active quest
   (`job_id`) with tracked steps; no model call. They sit beside the skills jobs in the
   Skills panel, which want goods gathered or made.
5. **Party of two companions** (done): up to two companions. One DM call still
   returns a reaction per companion (`companions`, matched by name), and with two each
   also nudges their view of the other (`toward_other`); bonds start from alignment, an
   ultimatum comes at -50 and at -80 the one who likes the player less walks. Each
   companion is drafted with a personal quest and a keepsake item; the quest stays hidden
   until a camp scene (one DM call at each long rest with companions) brings it up, and
   finishing it gives +25 approval and the keepsake (rare where the item kind allows).
   A companion who leaves takes their quest with them. In fights, code-run allies guard a
   badly hurt friend if they're fighters (attacks on that friend have disadvantage), and
   the player can order each one: own judgment, focus a foe, or hold back (heal or ward,
   else dodge); `POST /play/combat/order` doesn't use a turn.
6. **Reputation-gated content and haggling** (done): all code, no new model calls.
   Factions at 30/60/85 give the titles Friend of / Sworn ally of / Champion of; at 60+
   a sworn blade may join a fight on the party's side (25%). Towns at 30+ show an
   uncommon item from the back room and at 60+ a rare one. Haggling is a Persuasion check
   (DC 15, plus affinity/20 capped at +-5), once per shop per day: prices x0.9 (x0.85 on a
   great roll) or x1.05 for the rest of the day. On the hostile side: a faction or town at
   -60 or worse puts a price on the player's head (bounty hunters on 25% of journeys), a
   town at -60 shuts its gates (travel stops outside), and at -80 the watch attacks once a
   day. People at -30 or worse don't offer quests. Fines, from the Standing view, move a
   faction or town 40 points toward neutral for 2 gold per point of ill will per two
   levels, once a week. Titles and bounties are added to the DM's STANDING brief.
7. **Living world** (done): `app/play/world.py`, all code, no model calls. The world
   ticks once per day the player rests (a long rest, or each day of Pass time). State lives
   in meta `world`: faction power (1-10) and relations, town prosperity (1-5), ruler,
   status and timed effects (festival, harvest, plague, siege), region bandits, and wars.
   Each day, wars may see a battle (power + d6; the loser's town is besieged, then taken)
   or a truce, and one event may happen (rivalry, which can start a war at -60; a pact;
   a faction rising or falling; a boom; plague; bandits), more often at a faster
   `world_pace` (a world-creation setting: still/slow/normal/fast). With `offscreen_fall`
   on, a starving besieged town can be razed and named NPCs can die, never where the
   player is and never a quest giver on an active quest. News items come from templates
   (meta `news`), appear in the story after a rest, go to a "Recent events" section of
   the codex entries they touch (the old text kept as a revision), and the latest reach
   the DM as WORLD NEWS. Effects have teeth: prices (festival x0.9, plague x1.2, siege x1.3,
   war x1.15), half-empty shelves in plague and siege, +1 road danger for bandits and for
   fighting in a region, no shop or recruits in a ruined town, and a captured town takes
   its new ruler's view of the player. Pass time costs 1 gold per person per day.
8. **World editor** (this stage): `app/editor/`, the Edit tab. `fields.py` types every
   editable field per kind (text, choices from the world builder's enums, links by id,
   clamped numbers) and recomputes template numbers (a people's bonuses and speed, a
   class's hit die, armor and saves). `edit.py` saves, creates and removes things, keeps
   the plain-name copies of links in step on a rename, and re-writes the codex entry
   (keeping its Recent events and its revisions; entries the player wrote keep their
   text). Every change goes in the `edits` table with what it replaced, and any edit can
   be undone (the undo is an edit too). `mapedit.py` paints terrain and regions with a
   brush, moves and adds towns and places (always on free land), and builds or removes
   roads (A* over land, as at creation). `regen.py` asks the world-building model for a
   new version of one thing as a draft that fills the form; nothing is saved until Save.
   `links.py` finds broken links (missing towns, regions, factions, peoples; places in
   the sea or on top of each other; codex entries about removed things; a start town or
   a character's location that's gone; people living in ruins) and offers fixes.
   `transfer.py` exports a world as one zip (world.db via SQLite backup, plus saves) and
   imports it as a new world, and lets the world pace settings change after creation.

Later: image generation and multiplayer.

## Accounts and playing with friends

- `app/accounts.py` keeps accounts, sessions, invite codes and world memberships in
  `data/accounts.db`. Passwords use stdlib scrypt; session tokens are stored as SHA-256.
- `app/api/access.py` is one middleware in front of every route. It refuses any peer that
  isn't loopback or Tailscale (100.64.0.0/10, fd7a:115c:a1e0::/48; home network with
  `server.allow_lan`), resolves the account from the `ttrpg_session` cookie, treats a
  request from this PC as the host (`server.local_is_host`, never through a proxy), enforces
  the online cap, refuses host-only routes (`rule_for`) and hides worlds a player wasn't
  invited to. After a successful write to a world it publishes `changed`.
- Finer ownership is in the routes: a character's `account_id` (older heroes belong to the
  host) decides who may start an adventure with it or delete it; `meta.lore_authors`
  decides who may edit a player's codex entry.
- `app/events.py` is an in-process pub/sub with one queue per browser, served as
  server-sent events at `GET /api/worlds/{id}/events`: `busy`/`live`/`idle` while the DM
  answers someone, `queue`, `changed`, `presence`.
- Play requests for one world queue behind a lock (`api/play.py _run`) instead of being
  refused, up to 8 waiting. World databases use WAL so reads don't block on a write.
- `host.bat` binds 0.0.0.0 and sets `TTRPG_SHARE_URL` to the Tailscale address for join links.

## One adventure per hero

A world is shared; each hero's adventure is their own (`app/play/adventures.py`).
`world_store.ADVENTURE` is a context variable holding the hero being played. While it is
set, the meta keys in `SCOPED_META` (`play`, `party`, `summary`, `quests`, `reputation`,
`revealed`) read and write `key@<hero id>`, and the message log is filtered by its
`adventure` column; `party` and `revealed` fall back to the world's own copy (the start
hex and its fog) for a hero who hasn't moved yet. Everything else (clock, news, shops,
entities, codex) stays the world's. The access middleware sets `ADVENTURE` from the
account's active hero (`active_heroes` meta) on every world request, so the play code is
unchanged. `POST play/start` and `POST play/switch` change the active hero; background jobs
clear it. Worlds from before this had one unscoped adventure: `split_legacy` gives it to its
hero the first time the world is opened, and resets the world's start.

## The world clock

`app/play/clock.py` keeps the world's `clock` meta as `{day, seconds}` (game seconds into
the day; older worlds start at 08:00). One real hour is one game day (`SPEED` = 24).
`app/ticker.py` runs in the server's lifespan: every `TTRPG_CLOCK_TICK` seconds (5; 0 in
tests) it advances each world someone is in (an open event stream, or a request within two
minutes, recorded in `AppState.visits`) by the real time since its last tick, capped at 30 s
so a sleeping PC doesn't fast-forward. A world whose play lock is held catches up next tick.
Each new day runs `clock.new_days`: one `world.tick` for every hero at once (towns where any
hero stands are spared, as are all quest givers), news into every running adventure, and a
`clock` event. Long rests are once per game day (`play.long_rest_day`), short rests twice
(`play.short_rest_day/short_rests`); travel no longer moves the clock; `pass-time` skips days
only when no other player is in the world.


## Parties and the group DM

`play/parties.py` keeps world meta `parties` (party id = the leader's hero id = the
adventure the party plays in; `members` leader first; `brought` = companions each member
brought, which leave with them) and `party_invites` (10 minutes). The request's hero is
`HERO` and its adventure `ADVENTURE` (`adventures.act_as`): a member's requests run in the
leader's adventure, and `session._require` returns the acting hero's own sheet. Other
players' heroes in the adventure are "fellows": they're in the DM context (`GROUP_NOTE`,
`fellow_brief`), fight as player-controlled combatants (`pc`, `pc2`…, each with its
`character_id`), and share XP, quest rewards and rests. A party is at most `MAX_SIZE` 4, companions
included (`companion_room`). Invites and joins need the same tile and no fight. Leaving
copies the party's hex and fog into the hero's own adventure.

Group turns live in `api/play.py`: with two or more players online *and* playing a hero
of the party (`_online_players`), `POST play/act` gathers actions per adventure
(`_gathering`) until everyone has spoken, the window (`server.action_window_s`) runs out,
or someone posts `play/act/now`; `DELETE play/act` takes yours back. `session.act(group=)`
then sends one DM turn with every action; `CheckRequest.roller` names who rolls
(`pending_check.hero`). Events: `gather`, `party`. `POST play/chat` adds a `chat` message
(the DM sees it as TABLE TALK). `GET play/party` (roster, who's here, invite, gathering),
`GET play/others` (every hero's hex for the map).

Turn locks are per adventure (`_key` = world:adventure; `world_busy` for saves and the
ticker). `llm/gate.py` `GpuGate` admits up to `llm.parallel` generations at once on the same
model, strictly first come first served; another model waits for the card to empty.
`POST /api/llm/bench` (host) times 1, 2 and 4 narrations at once and recommends one.

## Fighting together

`combat.start_combat(players=)` adds the other players' heroes, controlled "player"; the
budget uses the whole party at its average level. `session._my_turn` makes each hero act
only on their own turn. `Combatant.auto` marks a hero the game plays while their player is
away (`advance_to_player` runs `_ally_turn` for them and logs an "auto" line);
`session.combat_auto(away=)` updates who is away and plays on, and with `away=None` makes
the current hero Dodge when their time is up (a "timeout" log line). `api/play._fight_upkeep` runs
after every play request (and group flush): it plays away heroes and arms the turn timer
(`server.turn_timer_s`, copied into `Combat.turn_seconds`; `turn_started` is set as each
turn begins). With two or more players in the fight, `_round_line` asks the DM for a
`RoundLine` sentence per round. Victory with fellows: gold split evenly (the odd coins to
the hero who ended it), items go to `play["loot"]` (60 s); `POST play/loot/{id}`
need/pass; `settle_loot` rolls d100 among needers once everyone here has answered or time
is up (also checked on `GET play` and by a timer); nobody needing it gives it to the leader.

## Skills (gathering)

Twelve skills, each a code template (`skills/catalog.SKILLS`) with a group (gathering,
making, other), a material kind, a verb and the terrains it's found on. A world can rename
them (world meta `skill_names`, written by the materials step when `skills` is
"generated"); the mechanics never change. Levels follow the classic 1-99 XP table
(`XP_AT`). Six tiers of material need levels 1/15/30/45/60/75; XP per success grows 2.15×
per tier; success odds are 45% at the tier's level, +2% a level, 25-95%; a try every
3.5-6 s. At `skill_pace` 1 that's about an hour to level 30 and 64 hours to 99.

`spots.spots_at(hex)` derives a tile's spots from its terrain (plus "coast" and
"settlement"), its region's danger and a sha256 of the world seed, so everyone sees the
same spots and old worlds have them too. Agility and Thieving are in every settlement, at a
tier set by its size; Agility also on some hills and mountains.

Training lives on the hero's sheet (`training`, `skill_xp`). `training.start` queues up to
30 minutes; `advance` settles every try due up to now (material items stack and count
against the 28-slot pack; Thieving pays gold and a miss can get you caught: −1 standing
with the town). `service.settle` runs on every skills request and on the ticker
(`Ticker.train` → `tick_world`, which also stops heroes whose player is offline and sends a
"skills" event). Travel and a new fight stop the party's training
(`session._stop_training`); moving off the tile stops it at the next settle. Agility scales
rough-terrain travel costs by up to 30% (the party moves at its least nimble player's pace).
Banks (`world meta banks`, keyed by account) open in any settlement. Skills never enter
combat formulas.

## Skills (making) and jobs

`skills/recipes.py` builds every recipe in code (154 of them): for each material tier,
smelting (2 ore → bar), forging gear from bars (`SMITHING`, plate from tier 2), carving from
logs (`WOODWORKING`), leather from hides (`CRAFTING`, studded also takes a bar), rings from
bars, cooking fish and brewing potions from 2 herbs. A recipe needs `TIER_LEVEL[tier]` plus a
per-item offset. Gear comes out of `items.make_item` at `RARITY_BY_TIER` (common, common,
uncommon, uncommon, rare, rare); food and potions are consumables with their own `heal`
(`FOOD_HEAL`, `POTION_HEAL`), and food is eaten rather than drunk. Stations: fire anywhere,
anvil and workbench in settlements. `training.start_make` uses the same timed engine as
gathering (`training["recipe"]`, `count`); `_make_once` checks the materials, rolls
`recipes.chance` (75% at the recipe's level, +2% a level, 60-98%), and on success takes the
inputs and adds the output. A failed cook burns the fish (`lost`); other failures only cost
the time. A full pack stops it before any inputs are used.

`skills/jobs.py`: `board(store, town, day)` is seeded by world seed, settlement and day, so
everyone sees the same jobs: 1-3 by size, plus a guild job in towns and cities (×1.5 goods,
×1.25 pay). Each asks for a gathered material or a recipe's output at a tier the town deals
in, from a named resident. `hand_in` takes the items, pays gold and skill XP, adds +1 town
standing and records the job in world meta `jobs_done` (first come). No model call.

## Trading and host tools

`play/trade.py`: world meta `trades` (lapse after `TTL_S`, 600 s). `open_trade` needs another
account's hero on the same tile, neither in a fight nor another trade. `offer` validates and
resets both acceptances; `accept` swaps once both have accepted, re-checking the goods and
pack space on the in-memory sheets and saving only if it all fits. Routes in `api/trade.py`
(`/play/trade`), with a "trade" event naming both heroes and one "trade" story line per
adventure.

Backups: `saves.backups(store, started)` (called by `Ticker.back_up` after each clock step
of an awake world) makes a "daily" save when none exists since the server started or in 24
hours (`KEEP` 14) and a "recent" one every `RECENT_EVERY_S` (600 s, `KEEP` 6). Loading any
save publishes "rewound" {minutes, by}; other players' Play views reload. `POST
members/{account}/kick` (host) ends the account's sessions (`Accounts.send_home`) and
publishes "kicked", which reloads that player's page to the login. `PUT skills/names` (host)
renames skills (world meta `skill_names`); `skill_pace` joined the editor's settable settings.


## Card fights (stage 1 of the card-battler rework)

Plan: https://claude.ai/artifact/UBfLy2PX7d7CyFFLDa179P. Stage 1 is the engine only; play
still uses `combat.py` until later stages wire cards in. When cards are earned (rewards,
loot) is still open and gets decided in one combined cards-and-balance pass.

`play/cards/catalog.py`: a card is a plain dict (type, cost 0-3, target, effects, keywords,
tier, spend, fallback). One value curve prices every card (`value`, `check`): 1 Action buys
about 6 damage or 5 Guard at level 1, `budget` grows 20% a level (`power`) and +40% per tier
for cards that also spend. Templates: weapon cards by base type (light, versatile, heavy,
reach, ranged), Brace cards from armor (heavier armor pays for more Guard via `paid`),
Shield Bash, one role card, and class abilities (`ability_card`: effect template + tier;
utility abilities are not cards). Tier 1+ cards spend what the ability costs today through
`abilities.can_use`/`spend` (slots, points or uses by ruleset; pool for techniques) and play
their tier 0 `fallback` when nothing is left. `upgrade` makes the + version.

`play/cards/statuses.py`: the seven conditions as stacks plus Might and Taunting, the same
for heroes and foes. `play/cards/foes.py`: tier stats at level 1 (HP 12/22/70/130), foe HP
grows with `power(level)`, foe blows with the party's average HP over 40, so fights last
about as long at every level. `fit` sizes the DM's specs with threat points (7 per hero,
no growth with level); `room` turns unused budget in a big party into tougher foes.
`pattern` turns tier + `tactics.pick_special` into a cycle of intents (attack, guard, buff,
charge then area, afflict, junk Tangle cards); bosses switch to `phase_two` at half HP.

`play/cards/engine.py`: `start_battle` (ambush "party"/"foes"), `play_card`, `end_turn`
(foes act once every non-away player is ready; companions and away heroes are played by
`policy.play_turn` first), `use_belt` (free), `flee` (d20, whole turn), `demand_surrender`
(d20 once shaken, not against a boss), `view` (a player's own hand only), `xp_total`.
Morale as in classic fights. Guard clears at the start of the owner's turn; Ward lasts.
`play/cards/decks.py`: deck, belt and fighter from a sheet; HP x4 (`HP_SCALE`) until the
migration stage; Guard and healing are scaled to the hero's own HP (`scale_defense`).

Tests: `tests/test_cards.py` (rules), `tests/card_balance.py` + `tests/test_card_balance.py`
(simulator windows by role, level, difficulty, empty pool and party size).

Stage 2 (decks from characters): sheets carry `hp_scale` (`rules.character.hp_scale`,
`set_hp_scale`; `CARD_HP_SCALE` 4). Level-up gains and previews, short rests, potions and
food, and healing abilities outside fights multiply by it (messages show "×4"). No world is
switched yet: stage 3 adds the per-world Combat setting, and `decks.convert(sheet)` moves a
hero onto the card scale (same share of health; the fallen stay at 0). `decks.given(sheet)`
rebuilds the cards gear, role and known abilities give, each with a stable `id`
("key@source#n"); `sheet["deck"]` holds `earned` cards (how they're earned is still open) and
`left_out` ids; `build_deck` is the active deck (12-25 cards). `catalog.card_text` writes a
card's rules in words. `GET /api/worlds/{w}/characters/{id}/deck` (`deck_view`) feeds the
read-only Deck section on the character sheet (`Deck.tsx`).

Stage 3 (card fights in play): world setting `combat` ("classic" | "cards", world creation
and Edit > World settings). Changing it runs `cards.style.apply(store)`, which moves every
hero and companion onto that style's HP scale; new heroes are fitted by `style.fit` when made.
In a "cards" world, `session._new_fight` starts `_new_card_fight` (heroes pc, pc2..., allies
ally1...; sheets fitted first) and `play["combat"]` holds the engine's battle dict with
`kind: "cards"`. `cards.fight.CardFight` wraps it with the few fields the session's shared
code reads (status, round, log, xp, seats), and `fight.describe` writes each log entry as one
story line (messages carry `data.cards`). `POST /api/worlds/{w}/play/cards`
{move: play|end|flee|surrender|belt, uid, target_id, index} → `session.card_action`; flee
adds the best of Athletics/Acrobatics, surrender the best of Persuasion/Intimidation. After
each move `_after_cards` writes the log, copies HP (÷ `card_factor`), resources and belt use
back to sheets (`_sync_cards`), and ends the fight the classic way (XP, loot, DM aftermath).
The classic combat endpoints refuse card fights. The UI's `CardBattle.tsx` sits in the main
column under the story: foe rows with intents, the party, Actions, piles, the hand (click a
card; cards with several possible targets then ask for one), belt, End turn, Flee and Demand
surrender (only once foes waver). The turn timer for card fights comes with stage 6.

Stage 4 (companions in card fights): companions (and away players) still play after the
players end their turns, by `policy.play_turn`. `policy.preview(battle, id)` plays that turn
on a copy of the fight (companions ahead in line first) and `engine.view` sends it as each
companion's `plan` [{card, target id}], so players see what their allies will do. Orders
(`engine.set_order`, the same POST play/combat/order as classic fights): `free`; `focus` a
foe (single-target cards only aim at it, row cards at its row; the order lapses when it
falls); `hold` (no damage cards: guard, ward, heal, help). A friendly faction may send
`decks.helper` (a longsword-and-chain-shirt soldier, 1.5× a standard foe's HP) via
`start_battle(helpers=...)`, which joins after the foes are sized. Town guards come as foes
through `_new_fight` as before. The UI numbers same-named fighters ("Bandit 2").

Stage 5 (changing a deck; how heroes *gain* cards is still open): `play/cards/building.py`.
`sheet["deck"]` also holds `upgraded` and `removed` card ids and `camp_day`; `decks.given`
and `collection` apply them (upgrades via `catalog.upgrade`, removals skip the card for good).
Choosing cards (`left_out`) works in a town or at camp (the day of the party's long rest,
`play.long_rest_day`); one free camp upgrade a day; trainers at craft guilds
(`jobs.has_guild`) upgrade for 20+10×level gold or drop a card for 30+15×level. The active
deck stays 12-25 cards. `GET/POST /api/worlds/{w}/play/deck` (`session.deck_info`,
`deck_change`); `DeckBuilder.tsx` is the "Your deck" panel in Play (cards worlds only).
`view()` sends `combat_style`. Deferred to the cards-and-balance pass with the open card
question: card picks, the LLM-drafted class card pool, Charms on loot, companions picking
cards, card budget checks in the ability book.

Stage 6 (card fights with friends): every player's hero plays at the same time; the foes
move once each player still at the table has ended their turn (`engine.end_turn`, which
refuses a second end). `_start_round` stamps `battle["phase_started"]`; with two or more
players present, `api.play._arm_turn_timer` arms a round timer (`server.turn_timer_s`,
stamp = fight id + round) and on expiry `session.combat_auto(away=None)` calls
`engine.time_out`, which plays the hands of everyone still choosing (logged as "Time's
up...") and moves on. Away players' heroes are `auto` and played by `policy` every round
(`_cards_auto`). Rewards, need/pass loot and the DM's one line per round work as in classic
fights. The battle screen shows who's still choosing and the seconds left.

## Card power build (December 2026)

Seven stages: levels 1-50; rarity, slots, capes and card power; drops everywhere; grind
spots; offline progress; ASCII art; switch-over and balance.

Stage 1 (levels 1-50): `app/rules/levels.py`. Classes, abilities, spell tiers, technique
pools, subclasses and features are still written for ten **ranks**; each rank spans five
hero levels (`rank(level)`, `first_level(rank)`: rank 3 = level 11, rank 5 = level 21).
Ability data keeps its `level` field on the rank scale (the ability book, subclass forms
and the UI show `first_level` via `rules.ts` `levelOfRank`). Gates (proficiency, extra
attack, ability increases at 16 and 36, subclass at 11 via `SUBCLASS_HERO_LEVEL`, fines,
trainer prices, classic fights) use `rank`; smooth growth (card values and card foes' HP via
`catalog.power`, 4% a level; quest rewards) uses `span(level)` = 1 + (level-1)/5. HP comes
a fifth of a rank's worth each level (`share_of_rank`), so a rank's first level has exactly
the old level's numbers. XP to reach level L is 70×(L-1)², laid out for 1-100 in about 150
hours of play (level 50, the cap for now, in about 37); fights give the same XP at every
level. Gear (weapon, armor, shield) has a `level` requirement: the level of the hero it
dropped for (loot, finds, quest keepsakes) or its rarity's floor (`RARITY_LEVEL`), enforced
by `items.equip`; older items without one need none. `tests/balance.py` `hero(role, n)`
builds a hero at the start of rank n.

Stage 2 (rarity, slots, capes, card power): six rarities in `rules/items.py` (`RARITIES`,
grey/green/blue/purple/orange/gold in the UI, `RARITY_LEVEL` floors 1/3/6/16/26/26). Gear
cards grow 10% a step (`catalog.rarity_factor`); from rare up `with_affixes` adds one extra
(two from legendary), picked from the item id so an item always gets the same: attack cards
get Burning, Poison, Frightened or Reach, helpful cards Ward, Keep or Might. `catalog.check`
allows the rarity's room. Slots: weapon, off-hand (shield or a light weapon,
`equip(..., slot="offhand")`, `item["offhand"]`, `items.offhand()`), armor, cape, ring,
amulet (bases cloak, mantle, ring, amulet). `play/cards/gear.py`: trinket cards (cape 1-2,
ring 1, amulet 1) and passives (`ward_start`, `might_start`, `guard_first`, `draw_first`);
unique weapons/armor get one signature passive; `UNIQUE_CAPES` are hand-made (two passives,
own cards, `item["signature"]`). The engine applies passives at the start (`hero(passives=)`,
log type "passive"). Card power (`decks.card_power`): mean card value of the active deck,
passives counted as cards, defence unscaled, over `CP_UNIT` so a new hero is about 100; on
the play view, sheet, party roster and deck screens. Card battles take their id from the
fight's rng (so seeded simulations repeat exactly).

Stage 3 (drops): `app/play/loot.py`. Personal loot: after a win every hero in the party
rolls their own drops (`roll_drops`, at their level) and pocket finds (`pouch_finds`);
need/pass is gone (old `play["loot"]` entries still settle). Drop chance per foe: minion 5%,
standard 10%, elite 40%, boss 100%; rarity 60/25/10/4/1 (elites keep the best of two rolls,
bosses three and never common; unique items come from grind spots in stage 4). One drop in
five is a technique scroll (`make_scroll`, base "scroll", `item["card"]`): POST play/learn
adds the card to `sheet["deck"]["earned"]` (id "earned:..."). POST play/salvage gives 25%
of the price in gold or 1-3 materials (bars, woods or beasts by base; tier from rarity and
level); deck action "salvage" lets a learned card go for `CARD_GOLD`. Legendary and unique
items bind on pickup (`item["bound"]` = hero id; trades refuse them). Shops sell common and
uncommon only; crafted gear needs level 1 + 9 × tier.

Stage 4 (grind spots): `app/play/grind.py`. `compute(store)` places 2-4 spots per region
(danger 1: 2, 2-3: 3, 4-5: 4) on free land tiles (no settlement or site, never side by side),
chosen by the world seed, so nothing is stored but their names (world meta `grind_spots`,
written once by the worldgen step "grind" after the map; spots it skips, and worlds made
before, get names from the code). Region danger sets the level band (1-10 ... 41-50) and the
region's spots spread across it; the top one is its hardest (`hardest`, the only place a
unique drops, `UNIQUE_CHANCE` 0.1% a fight). Recommended card power and foe damage come from
`REF_CP` / `REF_HP`, measured on `tests/balance.py` heroes (`tests/test_grind.py` keeps them
honest); offline card power is 1.5×. A spot's fight (POST play/grind/fight, card worlds only)
uses `engine.start_battle(foe_level=, foe_hp=)`, so foes are the spot's level whatever the
party's; the battle records `grind`, its loot is the spot's level, and its end never calls
the DM. `play["grind"]` holds the run (spot, name, streak, won, well): every fifth fight in a
row is the spot's boss, and beating it fills the well; POST play/grind/well is a short rest
(`session._breather`) that doesn't use the day's two. Losing, fleeing or travelling ends the
run. GET play/grind (Grind panel), map `grind` markers, `GrindBar` under the story.

Stage 5 (offline progress): `app/play/away.py`. POST play/away leaves the party grinding the
spot it stands on (needs average card power ≥ the spot's offline figure); DELETE calls it
back; POST play/away/seen clears the report. The run (`play["away"]`) waits until none of
the adventure's players is present, then the ticker plays one fight every 4 minutes for up
to 12 hours: every hero `auto`, belts empty, drops at half chance (`roll_drops(chance=)`),
the well drunk as soon as it fills, no fight started while anyone is under a quarter of
their HP, and a lost fight leaves everyone on a quarter with their gold. A gap of over two
minutes between ticks means the server was off, and pushes the run's times on by it. A
player coming back, or the party travelling, ends the run; the report stays on the play
view ("While you were away") until read. World meta `away_runs` lists adventures with a run.
Skills: training started with `away` (the default) carries on when its player leaves
(`training.go_away`): at half speed, for up to 6 hours, with the same server-off rule;
coming back stops it with its summary line (`come_back`). The ticker's `background` set
holds worlds with either kind of work, found at start-up, so they're ticked (without their
clock) while nobody is in them.

Stage 6 (ASCII art, thinking per job): `app/art/`. `frame.clean` fits a drawing to 20×8
(28×12 for bosses): plain ASCII only, fences and margins stripped, centred, cropped, and
rejected when it's text, far too wide or tall, or too empty or solid. `library` holds
hand-made pictures picked by the subject's words (creatures first for foes). `gallery`
keeps world meta `art` (design key → rows, by "ai"/"library") and `art_queue`; one picture
per card key (`card:<key>`), foe name (`foe:<name>`) or boss (`boss:<name>`). Card fight
views and the deck screen carry `art` on cards and foes (null while queued). `draw.ArtWorker`
(started in `main.py`, `TTRPG_ART_TICK`) draws queued designs with `llm.art_model` (world
model by default) once nothing else has used the model for 90 s (`LMStudioService.last_used`,
art calls don't count), two tries then the library; with "off" the library fills the queue.
Thinking per job: `llm.thinking` {worldgen, drafts, names, art, play} over each model's own
`reasoning` ("model" keeps it); calls pick their job with `llm.structured.job(...)`
(default by role: worldgen or play). POST /api/llm/bench/art draws 20 designs with thinking
off and low, keeps the setting the checker passes more often (faster on a tie) and saves it.

Stage 7 (classic fights removed): `play/combat.py`, the Fights setting and the classic
fight panel are gone; every fight is a card fight. `cards/style.settle` runs once per world
(from `session.get_play`, world meta `cards_only`): every character moves onto the card HP
scale (same share of health) and the old `combat` setting is dropped; `get_play` also
breaks off a classic fight left half-finished in a saved adventure. New heroes and
companions go straight onto the card scale (`style.fit`). `tactics.py` keeps only what card
foes use (specials, morale). `tests/balance.py` keeps the test heroes and encounter lists;
`tests/card_balance.py` is the simulator.

Stage 7 balance pass (simulator: `tests/card_balance.py` `fights`, `run_sheet`, `geared`,
`grind_run`; guard rails in `tests/test_card_balance.py`): ordinary fights are won at every
rank 1-10 (levels 1-46) by parties of 1-4; rare gear beats common against a boss; a martial
or hybrid hero at a spot's top level grinds 10+ fights in a row with the well. Card power
now counts a card that spends slots or pool points mostly at its fallback strength
(`decks.SPEND_SHARE` 0.25): spell-heavy decks ran dry in a run of fights long before their
old card power said (caster 482 vs martial 314 at level 41; now 347 vs 262).
`grind.REF_CP` is the five roles' median, not their mean, so recommended card power is a
typical common-geared hero of that level.
