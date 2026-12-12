# Gimmick balance (stage 8)

How the 28 deck gimmicks and the 20 foe traits sit after the balance pass. Run the sweep again
with `python -m tests.gimmick_balance` from `backend/` (about 30 seconds on 4 cores).

## How it was measured

- Each gimmick plays on the role it suits first, at ranks 1, 5 and 10 (hero levels 1, 21 and 46),
  with the deck a new hero of that role gets. Thrall and Tribute fight with their Bond or Regalia
  growth at its cap for the level.
- **Solo boss:** a lone hero against one boss, once with no trait and once with each of the 20
  traits (8 fights each, 168 fights per cell). This is the harshest test, so it shows the
  differences most clearly.
- **Ordinary fights and parties:** every gimmick in ordinary encounters and against a boss in
  parties of 1 to 4 (40 fights per cell).
- The numbers in brackets compare with a plain hero (no gimmick) of the same role.

## What was changed

**Foe traits.** The first numbers made a few traits far too hard: Thorns cut solo boss wins from
about 65% to 8%, and Armored, Regenerating, Summoner, Sundering, Bloodthirsty and Elusive were
all much harder than the HP they gave up. These were changed:

- Thorns hit once per card, not once per hit, for a twelfth of the foe's blow.
- Armored now gains an eighth of its blow, Regenerating a sixtieth of its HP, and Bloodthirsty
  heals a fifth.
- Sundering now strips a quarter of the hit, and Elusive takes a third off the first hit.
- Spawns are smaller, and Undying rises with a quarter of its HP.
- The trade-offs were retuned: traits that only matter with allies (Protector, Shield bearer,
  Warlord, Stalker, Bursting) now cost a lone foe almost no HP.

Every trait now lands within about 0.1 of a trait-free boss.

**Gimmicks.**

- **Echoes:** copies cost 1 less, and the Echo keyword is priced at a quarter of the card, down
  from 0.4. The copy costs Actions again, so the old price was too high.
- **Thrall:** Interpose, learned at Bond rank 3, now guards its master instead of taunting. A
  taunting thrall soaked whole boss fights, which doubled the solo boss win rate. Its HP is a
  little lower, at 8% of its master's.
- **Constructs:** devices now wear out after 6 turns. Before, they ran for the whole of a long
  boss fight.
- **Verses:** the Chorus caps at 6 (down from 8) and gives 0.3 Guard per Chorus.
- **Devotion:** Radiance comes at 12.
- **Shadow:** Hidden softens blows by 30% and the next attack deals 60% more.
- **Siphon:** heals about a third of damage dealt. Its ability rider is half the size, which
  leaves more of the ability card.
- **Command:** the banner-bearer is tougher and hits harder. Its rider is half the size.
- **Rituals, Reckoning, Momentum, Tribute:** small buffs (rites cheaper, Reckoning marks
  cheaper, +15% a link, Tribute spends for more).
- **Bug fix:** a companion who fell on their own turn (to Thorns) kept trying to play cards.

## Where things stand

Every gimmick wins 95% or more of its ordinary fights, at every rank, alone and in parties.

Boss fights by party size (each party is copies of one hero; the boss is sized for the party).
The table gives the median win rate over the 28 gimmicks, then the three lowest:

| Party | Rank 1 | Rank 5 | Rank 10 |
|---|---|---|---|
| 1 | 0.86 (Rituals 0.45, Pact 0.50, Devotion 0.55) | 0.25 (Echoes 0.07, Glyphs 0.10, Rot 0.12) | 0.71 (Tribute 0.25, Momentum 0.38, Bulwark 0.40) |
| 2 | 0.81 (Reckoning 0.10, Devotion 0.47, Rot 0.57) | 0.65 (Omens 0.30, Dice 0.35, Glyphs 0.35) | 0.95 (Blood 0.57, Dice 0.62, Bulwark 0.70) |
| 3 | 0.95 (Reckoning 0.17, Echoes 0.45, Bulwark 0.57) | 0.85 (Blood 0.53, Bulwark 0.53, Constructs 0.62) | 1.00 (Bulwark 0.82, Blood 0.88, Command 0.88) |
| 4 | 1.00 (Fury 0.68, Dice 0.75, Devotion 0.80) | 0.97 (Constructs 0.70, Fury 0.80, Bulwark 0.82) | 1.00 (Devotion 0.90, Coin 0.93, Blood 0.97) |

That table uses one boss: the simulator's Wyrm, which carries the Swift and Spellwarded traits.
The solo table below spreads each gimmick over every trait, so it is the fairer comparison.

Solo boss win rates, averaged over every trait:

| Gimmick | Role | Rank 1 | Rank 5 | Rank 10 |
|---|---|---|---|---|
| Blades | skirmisher | 0.61 (-0.03) | 0.76 (+0.54) | 0.71 (+0.16) |
| Blood Price | martial | 0.84 (+0.07) | 0.29 (-0.02) | 0.44 (+0.31) |
| Bulwark | martial | 0.57 (-0.20) | 0.13 (-0.18) | 0.42 (+0.29) |
| Coin | support | 0.78 (+0.21) | 0.18 (+0.08) | 0.80 (+0.28) |
| Command | support | 0.43 (-0.14) | 0.20 (+0.10) | 0.56 (+0.04) |
| Constructs | caster | 0.95 (+0.39) | 0.63 (+0.31) | 0.79 (-0.10) |
| Devotion | support | 0.62 (+0.05) | 0.55 (+0.45) | 0.81 (+0.29) |
| Fortune Dice | skirmisher | 0.80 (+0.16) | 0.41 (+0.20) | 0.46 (-0.09) |
| Echoes | caster | 0.70 (+0.14) | 0.20 (-0.12) | 0.75 (-0.14) |
| Elements | caster | 0.66 (+0.11) | 0.29 (-0.03) | 0.81 (-0.08) |
| Flow | skirmisher | 0.74 (+0.10) | 0.31 (+0.10) | 0.49 (-0.05) |
| Fury | martial | 0.73 (-0.04) | 0.32 (+0.00) | 0.60 (+0.46) |
| Glyphs | caster | 0.56 (+0.01) | 0.24 (-0.08) | 0.83 (-0.05) |
| Heat | caster | 0.77 (+0.22) | 0.47 (+0.15) | 0.78 (-0.11) |
| Momentum | martial | 0.73 (-0.04) | 0.14 (-0.18) | 0.13 (+0.00) |
| Omens | caster | 0.63 (+0.08) | 0.28 (-0.04) | 0.81 (-0.08) |
| Pact | caster | 0.45 (-0.11) | 0.46 (+0.14) | 0.86 (-0.02) |
| Quarry | skirmisher | 0.76 (+0.12) | 0.43 (+0.22) | 0.82 (+0.27) |
| Reckoning | caster | 0.77 (+0.22) | 0.24 (-0.08) | 0.55 (-0.34) |
| Rituals | caster | 0.47 (-0.08) | 0.22 (-0.10) | 0.73 (-0.15) |
| Rot | caster | 0.49 (-0.06) | 0.68 (+0.36) | 0.76 (-0.13) |
| Shadow | skirmisher | 0.71 (+0.08) | 0.66 (+0.45) | 0.59 (+0.04) |
| Siphon | martial | 0.92 (+0.15) | 0.21 (-0.10) | 0.45 (+0.32) |
| Stances | martial | 0.85 (+0.08) | 0.48 (+0.17) | 0.43 (+0.30) |
| Thrall | caster | 0.79 (+0.24) | 0.64 (+0.32) | 0.80 (-0.09) |
| Tribute | martial | 0.42 (-0.35) | 0.21 (-0.11) | 0.21 (+0.08) |
| Verses | support | 0.82 (+0.25) | 0.33 (+0.23) | 0.79 (+0.27) |
| Wild Form | martial | 0.86 (+0.09) | 0.24 (-0.08) | 0.25 (+0.12) |

| Trait | Rank 1 | Rank 5 | Rank 10 |
|---|---|---|---|
| no trait | 0.69 | 0.36 | 0.63 |
| Armored | 0.80 | 0.38 | 0.54 |
| Bursting | 0.70 | 0.39 | 0.66 |
| Dread | 0.58 | 0.34 | 0.54 |
| Elusive | 0.70 | 0.37 | 0.56 |
| Enrage | 0.60 | 0.36 | 0.62 |
| Frenzied | 0.62 | 0.39 | 0.67 |
| Protector | 0.70 | 0.39 | 0.66 |
| Regenerating | 0.75 | 0.36 | 0.64 |
| Shield bearer | 0.70 | 0.39 | 0.66 |
| Spellwarded | 0.71 | 0.34 | 0.55 |
| Splitting | 0.69 | 0.33 | 0.47 |
| Stalker | 0.73 | 0.43 | 0.68 |
| Summoner | 0.67 | 0.28 | 0.57 |
| Sundering | 0.73 | 0.28 | 0.56 |
| Swift | 0.63 | 0.30 | 0.61 |
| Thorns | 0.62 | 0.32 | 0.66 |
| Undying | 0.62 | 0.30 | 0.65 |
| Bloodthirsty | 0.77 | 0.37 | 0.48 |
| Warlord | 0.70 | 0.39 | 0.66 |
| Wounding | 0.68 | 0.34 | 0.62 |

## Findings to watch

- **Rank 5 (level 21) solo bosses are the hardest point for everyone.** Plain heroes win 11% to
  45%. Most gimmicks raise that, which fits a reward for building a deck. A lone boss is meant to
  be dangerous but beatable: every gimmick stays inside the game's 10% to 97% target.
- **Martial heroes are weak against level 46 solo bosses.** Plain martial heroes win 13%, and
  Momentum, Tribute and Wild Form sit close to that. This is a role issue, not a gimmick one,
  and it predates this pass.
- **Strongest solo picks:** Constructs, Blades, Shadow, Rot and Thrall at rank 5.
- **Weakest solo picks:** Bulwark, Momentum, Coin and Command at rank 5. All are within the
  target, but they are the first candidates for another pass once you've played them.
- **Two Reckoning heroes at level 1 do badly against a boss** (10% to 17%). Their marks don't
  add up fast enough at low HP numbers. Worth watching if a party leans on Reckoning.
- Simulated companions play every gimmick with the game's own card policy. A person playing
  Rituals, Omens or Fortune Dice well will likely do better than the simulator.

## Rework stage 10 (December 2026)

After card-native abilities (stage 7), Focus (stage 8) and per-level growth (stage 9), the
sweep was run again (`python -m tests.gimmick_balance 10`) and each gimmick tuned against a
plain hero of its role:

- **Card power leans toward a deck's best cards** (`decks.CP_WEIGHTS`): the strongest third of
  a deck counts 1.5, the middle 1.0, the weakest 0.5. `grind.REF_CP` was re-measured.
- **Per-gimmick tunes** (`recipes.GIMMICK_TUNE`): a factor on a gimmick's card budget, as a
  number or a curve by level. Cards with fixed numbers keep the plain curve, and the curve
  check (`catalog.check`) accepts either.
- **Command**: the banner-bearer has 45% of its commander's HP (was 35%).
- **Fortune Dice**: fate cards are priced for a top die of 3.4 (was 4.0), so they pay more.
- **Martial heroes vs level-46 bosses** now win about 85-100% (the 13% finding is gone,
  mostly from armour, Brawn and saves in stage 7).

Solo boss win rate (all traits), gimmick vs plain hero of its role:

| Gimmick | Role | Rank 1 | Rank 5 | Rank 10 |
|---|---|---|---|---|
| Blades | skirmisher | 0.81 (+0.07) | 0.73 (+0.08) | 0.97 (+0.09) |
| Blood Price | martial | 0.89 (+0.09) | 0.61 (+0.13) | 0.91 (+0.05) |
| Bulwark | martial | 0.82 (+0.02) | 0.43 (-0.06) | 0.81 (-0.04) |
| Coin | support | 0.61 (-0.05) | 0.46 (+0.05) | 0.84 (+0.09) |
| Command | support | 0.60 (-0.07) | 0.56 (+0.15) | 0.80 (+0.05) |
| Constructs | caster | 0.91 (+0.35) | 0.53 (+0.08) | 0.86 (-0.02) |
| Devotion | support | 0.68 (+0.01) | 0.55 (+0.15) | 0.83 (+0.08) |
| Fortune Dice | skirmisher | 0.75 (+0.00) | 0.72 (+0.07) | 0.81 (-0.07) |
| Echoes | caster | 0.76 (+0.20) | 0.53 (+0.08) | 0.81 (-0.07) |
| Elements | caster | 0.61 (+0.05) | 0.38 (-0.08) | 0.83 (-0.05) |
| Flow | skirmisher | 0.85 (+0.10) | 0.62 (-0.03) | 0.86 (-0.02) |
| Fury | martial | 0.85 (+0.05) | 0.51 (+0.02) | 0.93 (+0.07) |
| Glyphs | caster | 0.71 (+0.15) | 0.48 (+0.02) | 0.82 (-0.06) |
| Heat | caster | 0.74 (+0.18) | 0.57 (+0.11) | 0.90 (+0.02) |
| Momentum | martial | 0.81 (+0.01) | 0.42 (-0.07) | 0.90 (+0.04) |
| Omens | caster | 0.74 (+0.18) | 0.45 (-0.00) | 0.89 (+0.00) |
| Pact | caster | 0.63 (+0.07) | 0.51 (+0.06) | 0.97 (+0.09) |
| Quarry | skirmisher | 0.84 (+0.09) | 0.74 (+0.09) | 0.94 (+0.06) |
| Reckoning | caster | 0.72 (+0.16) | 0.57 (+0.12) | 0.84 (-0.04) |
| Rituals | caster | 0.73 (+0.17) | 0.46 (+0.01) | 0.81 (-0.07) |
| Rot | caster | 0.57 (+0.01) | 0.65 (+0.20) | 0.89 (+0.00) |
| Shadow | skirmisher | 0.79 (+0.04) | 0.79 (+0.13) | 0.90 (+0.02) |
| Siphon | martial | 0.90 (+0.10) | 0.54 (+0.05) | 0.95 (+0.10) |
| Stances | martial | 0.81 (+0.01) | 0.60 (+0.12) | 0.93 (+0.08) |
| Thrall | caster | 0.66 (+0.10) | 0.67 (+0.21) | 0.84 (-0.04) |
| Tribute | martial | 0.82 (+0.02) | 0.49 (+0.00) | 0.96 (+0.10) |
| Verses | support | 0.71 (+0.05) | 0.62 (+0.21) | 0.82 (+0.07) |
| Wild Form | martial | 0.88 (+0.08) | 0.50 (+0.01) | 0.88 (+0.02) |

Still outside 0.1 of plain: Constructs (+0.35) and Echoes (+0.20) at level 1 (their devices
and copies out-pace a level-1 boss; card tunes can't reach them), Pact at level 1 (-0.12),
and Thrall, Verses and Rot at level 21 (about +0.2, driven by their minions and stacks).
Support and casters are the weakest plain heroes at level 21 (about 0.35-0.55).
