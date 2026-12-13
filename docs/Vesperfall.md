# Vesperfall • first playable region

A mining town, a haunted abbey and a chance to bring home something your friends will want to see. Vesperfall is a handcrafted district attached to the starting hex of each world on this branch. A hero can go from the town to a group dungeon without changing characters or exporting anything.

## Try it on Windows

1. Extract the branch ZIP into its own folder. Install Python 3.11 or newer if needed. The setup script installs dependencies on the first run.
2. Double-click **Vesperfall-Demo.bat**. Select **Play Vesperfall** to make a new test world and start with Aveline. The demo uses port 8014 and separate saves under `data/vesperfall-demo`. Click an existing world instead to resume. The offline DM uses a scripted inn scene. Ordinary campaign text outside the region comes from a stand-in model and can be nonsense.
3. For the actual local DM, use **start.bat**, create a medieval high-fantasy world and choose a hero on **Play**. To use friends' browsers, use the existing **host.bat** setup and invite them through **Players**. Form a party from **Tabletop** with everyone on the starting hex, then choose **Explore Vesperfall**.
4. In an existing campaign, return to the original starting settlement on the hex map. Finish pending checks and journeys, then open **Play**. Back up valued saves before using a development branch. The adjusted XP curve can make an existing character eligible for multiple levels.

## A first evening

- **Walk** with WASD, the arrows or a click. The marker above a destination guides your character there automatically. Press E nearby to interact. Escape closes ordinary panels. The map handles long journeys.
- **Investigate** at the Lantern Inn. Tell Mara what you try. Finding the missing verse gives the party 3 opening Ward in abbey fights. Mara can restore your health for up to three gold. Use **Tabletop** for open-ended DM conversations, party management and the regular RPG systems.
- **Hunt** at the churchyard. Each win grants XP, five gold and a bell fragment per hero. The Grave Prior faces the party every third hunt by the initiating hero. Each hero has a 25% mantle chance and a guaranteed mantle on every third personal win.
- **Mine** three dusk ore at the silver vein. It replenishes every six seconds. Bring a fragment and the ore to the smith. Mining and smithing feed the existing skill XP pools. District materials stay in the hero's local supplies.
- **Compare** mantles in Spoils, equip one and show it to your party. The two independent rolls determine opening Ward and Guard. The standard deck engine scales defensive values to the hero's HP. Every mantle also feeds the existing cape card system.
- **Descend** into the abbey. The leader picks a temporary opening card for everyone. Choose one passage, win, then extract or draft again and risk the abbot. Use First Knell to mark a target and Hollow Echo to follow up in the same round. Your friend can supply the other half of the combo.
- **Return** to the overworld with gear and gold. A boss clear also earns each hero a card choice under Deck and records the party in the chronicle. The abbey can be run again. A disconnect does not extract you. Reopen the same world and character to resume a saved fight or draft.

## Loot table

| Source | Each base roll | Chance of perfect 6/6 on a mantle |
| --- | --- | --- |
| Churchyard | 1–6 | 1 in 36 |
| Leave after one wing | 2–6 | 1 in 25 |
| Smithy | 3–6 | 1 in 16 |
| Defeat the abbot | 4–6 | 1 in 9 |

The shrine restores a third of maximum HP and puts 15 gold at risk per player. The crypt grants 30 at risk and has an elite enemy. The abbot adds 45. The party may extract before the abbot. With permadeath off, defeat or flight in the abbey removes unbanked loot and run cards. Earned XP, previously owned equipment and banked gold stay with each character. Spent consumables stay spent. Permadeath uses the campaign death rules.

## What this build tests

This is one repeatable region with two walkable maps. It shares campaign heroes, decks, allies, the party action lock, save storage and combat timers. Positions within a map are cosmetic and reset on reload. Players see party positions while both are in the district. The leader controls shared choices while online. Other players play their own hands. A player may step back to the tabletop for party management. Finish or leave the abbey before travel or party changes.

Level 100 now takes 457,380 XP. The 100-hour estimate assumes about 4,574 XP per active hour. This target still needs measurement across playstyles. Abbot clears are counted on the character. Unlimited post-cap mastery, multi-party raids, a full regional economy and procedural walkable towns are future work.

## Next development decisions

1. Measure time to the first useful drop, time from one fight to the next, XP per active hour and the fraction of runs that end in extraction. Compare solo heroes and mixed parties, especially support classes.
2. Give several hunting grounds distinct targets and add a second profession that supplies an alternate dungeon route. Let the outcome of Mara's story change the district itself.
3. Add individual drafting and an expanded pool of run transformations. Test extreme combinations against the game engine's turn and draw limits.
4. Expand into a four-hero raid and long-term class mastery with sidegrades, optional difficulty and visible trophies. Keep open-world DM play available outside expeditions.

The checked-in UI is built with `npm ci`, `npm test` and `npm run build` in frontend. Run `python -m pytest -q -n auto` in backend after installing requirements-dev.txt. Test live LM Studio separately from the scripted demo.
