// Typed calls to the game server's JSON API.

export type StepStatus = "pending" | "running" | "done";

export interface JobStep {
  key: string;
  label: string;
  status: StepStatus;
  message: string;
}

export interface Job {
  id: string;
  kind: string;
  world_id: string;
  status: "pending" | "running" | "done" | "failed";
  steps: JobStep[];
  error: string | null;
  created_at: number;
  finished_at: number | null;
}

export interface ModelRequest {
  id: number;
  what: string;
  role: "worldgen" | "dm" | string;
  model: string;
  job: string;
  world: string;
  background: boolean;
  status: "waiting" | "running" | "done" | "failed";
  queued_at: number;
  started_at: number | null;
  ended_at: number | null;
  waited_s: number;
  ran_s: number;
}

export interface ContinentProgress {
  index: number;
  name: string;
  status: "ready" | "building" | "waiting";
  done: number;
  of: number;
  step: string | null;
}

/** What the models are doing for this world right now (GET /api/worlds/<id>/builder). */
export interface BuilderState {
  model: "stand-in" | "lmstudio";
  two_machines: boolean;
  art_model: string;
  job: Job | null;
  continents: ContinentProgress[];
  art_queued: number;
  running: ModelRequest[];
  waiting: ModelRequest[];
  elsewhere: number;
  recent: ModelRequest[];
}

export interface WorldSummary {
  id: string;
  name: string;
  tagline: string;
  status: "generating" | "review" | "ready" | "failed" | "unknown";
  created_at: number | null;
}

export type RebuildMode = "keep" | "remake" | "pick";

/** One part of a world the Rebuild page offers to keep or make again (app/worldgen/rebuild.py). */
export interface RebuildPart {
  key: string;
  step: string;
  label: string;
  needs: string[];
  pickable: boolean;
  entries: { name: string; line: string }[] | null;
}

export interface RebuildOptions {
  name: string;
  settings: WorldSettings;
  parts: RebuildPart[];
}

export interface RebuildChoice {
  mode: RebuildMode;
  keep: number[];
  instructions: string;
}

export interface WorldSettings {
  prompt: string;
  genre: string;
  tone: string;
  magic_level: "none" | "low" | "medium" | "high";
  tech_level: string;
  world_size: "small" | "medium" | "large" | "huge" | "epic";
  addons?: string[];
  continents?: number;
  endgame_continents?: number;
  race_count: number | null;
  faction_count: number | null;
  content_rating: "family" | "teen" | "mature";
  ruleset: "5e_like"; // one base ruleset: the D&D layer played on cards
  npcs_per_settlement: number | null;
  notes: string;
  seed: number | null;
  world_pace?: WorldPace;
  fog_sharing?: FogSharing;
  offscreen_fall?: boolean;
  skills?: "standard" | "generated";
  skill_pace?: number;
  review_steps?: boolean;
  invented_statuses?: boolean;
  second_opinion?: boolean;
}

export interface Continent {
  index: number;
  name: string;
  status: "waiting" | "building" | "ready";
}

export interface AddOnInfo {
  id: string;
  label: string;
  text: string;
  ready: boolean;
}

export interface Overview {
  name: string;
  tagline: string;
  premise: string;
  themes: string[];
  history: { name: string; summary: string }[];
  calendar_note: string;
}

export interface Opening {
  title: string;
  narration: string;
  starting_settlement_id: string;
  hooks: { title: string; summary: string }[];
  legends: { title: string; text: string }[];
}

export interface WorldDetail {
  id: string;
  status: WorldSummary["status"];
  error: string | null;
  settings: WorldSettings | null;
  overview: Overview | null;
  opening: Opening | null;
  start: { settlement_id: string; hex: [number, number] } | null;
  map_size: { cols: number; rows: number } | null;
  continents?: Continent[];
  counts: Record<string, number>;
  job_id: string | null;
}

export interface Hex {
  col: number;
  row: number;
  terrain: string;
  elevation: number;
  region_id: string | null;
  feature_id: string | null;
  road: boolean;
}

export interface MapFeature {
  id: string;
  kind: "settlement" | "poi";
  name: string;
  type: string;
  hex: [number, number] | null;
}

/** A journey under way: travel takes real seconds (20 a day on the road). */
export interface Journey {
  dest: [number, number];
  path: [number, number][];
  days: number;
  hex: [number, number];
  progress: number;
  left: number;
  trouble: boolean;
}

export interface WorldMap {
  size: { cols: number; rows: number };
  hexes: Hex[];
  roads: { from_id: string; to_id: string; path: [number, number][] }[];
  features: Record<string, MapFeature>;
  regions: Record<string, { id: string; name: string; biome: string }>;
  /** Each region's ruling faction (faction lands), or null. */
  lands?: Record<string, { id: string; name: string; colour: string; tax: number; patrols: number; welcome: string } | null>;
  party: { hex: [number, number] } | null;
  revealed: [number, number][];
  quests?: QuestMarker[];
  grind?: GrindMarker[];
  bosses?: BossMarker[];
  raids?: RaidMarker[];
  journey?: Journey | null;
}

/** A great foe's lair on the map (one the party has seen): a region boss or a world boss. */
export interface BossMarker {
  id: string;
  name: string;
  title: string;
  hex: [number, number];
  level: number;
  recommended: number;
  world: boolean;
  alive: boolean;
  /** When an empty lair gets a new boss (unix seconds), or null. */
  back_at: number | null;
}

export interface Lair extends BossMarker {
  description: string;
  region: string;
}

/** A grind spot on the map (one the party has seen). */
export interface GrindMarker {
  id: string;
  name: string;
  hex: [number, number];
  level: number;
  /** The levels its fights roll in. */
  band?: [number, number];
  recommended: number;
  offline: number;
  hardest: boolean;
}

export interface GrindFoe {
  name: string;
  threat: string;
  description: string;
  attack_name: string;
}

export interface GrindSpot extends GrindMarker {
  region: string;
  region_id: string;
  terrain: string;
  danger: number;
  description: string;
  foes: GrindFoe[];
  boss: GrindFoe | null;
}

/** What a spot drops, foe by foe, and what an hour of grinding there is worth (percent chances). */
export interface SpotDrops {
  foes: {
    name: string;
    threat: string;
    drop: number;
    scroll: number;
    rarity: Record<string, number>;
    pouch: number;
    gold: number;
    xp: number;
  }[];
  per_hour: { gold: number; xp: number; items: number; scrolls: number };
  fights_per_hour: number;
  unique?: number;
  shards?: { kind: string; chance: number; per_hour: number };
}

export interface GrindView {
  here: (GrindSpot & { drops?: SpotDrops }) | null;
  /** The great foe whose lair the party stands in. */
  lair: Lair | null;
  run: { streak: number; won: number; well: boolean; next_boss: boolean; to_boss: number } | null;
  party_cp: number | null;
  spots: GrindSpot[];
  boss_every: number;
  away: AwayRun | null;
  away_hours: number;
}

/** Relics (app/play/relics.py): quest relics in slots, curios, great relics from shards. */
export interface QuestRelic {
  id: string;
  name: string;
  description: string;
  legend: string;
  place: string;
  town: string;
  region: string;
  level: number;
  passive: string;
  owned: boolean;
  worn: boolean;
  claimed: boolean;
  quest: "active" | "completed" | null;
  guardian_here: boolean;
  guardian: string;
}

export interface Curio {
  id: string;
  name: string;
  description: string;
  text: string;
  owned: boolean;
}

export interface GreatRelic {
  id: string;
  name: string;
  description: string;
  text: string;
  owned: boolean;
  shards: number;
  /** Seconds until its power can be used again. */
  wait: number;
}

export interface RelicsView {
  slots: number;
  quest: QuestRelic[];
  collection: Curio[];
  uber: GreatRelic[];
  shards_needed: number;
  bonus: { gold: number; xp: number; check: number };
  towns: { id: string; name: string }[];
  heroes: { id: string; name: string }[];
  mounts?: { id: string; name: string }[];
}

/** Pets (app/play/pets.py). */
export interface Pet {
  id: string;
  name: string;
  species: string;
  description: string;
  tier: number;
  rarity: string;
  knack: string;
  knack_text: string;
  skill: string;
  check_bonus: number;
  level: number;
  xp: number;
  xp_next: number | null;
  active: boolean;
  source: string;
}

export interface PetsView {
  pets: Pet[];
  max_owned: number;
  wild: { name: string; description: string; tier: number; temperament: string; dc: number; knack: string; owned: boolean }[];
  seller: { id: string; animal: { name: string; description?: string; tier?: number }; price: number; knack: string }[];
  town: string | null;
  rations: number;
  tame_food: number;
}

/** Renown per region and squires (app/play/renown.py, app/play/squires.py). */
export interface RenownBuff {
  id: string;
  label: string;
  rank: number;
  text: string;
  next: string;
  cost: number | null;
}
export interface RenownRegion {
  region_id: string;
  name: string;
  here: boolean;
  points: number;
  free: number;
  title: string;
  today: number;
  buffs: RenownBuff[];
}
export interface Squire {
  id: string;
  name: string;
  people: string;
  from: string;
  errands: number;
  pack: Item[];
  slots: number;
  errand: { kind: string; label: string; seconds_left: number; qty?: number } | null;
  promote_after: number;
  can_promote: boolean;
  wage: number;
}
/** A region's chronicle track (app/play/track.py). */
export interface ChronicleRegion {
  region_id: string;
  name: string;
  lore: number;
  people: number;
  delves: number;
  points: number;
  next: number | null;
}

export interface RenownView {
  regions: RenownRegion[];
  daily_cap: number;
  max_rank: number;
  squire: Squire | null;
  chronicle: ChronicleRegion[];
  streak: number;
  town: string | null;
  hire_cost: number;
  wage: number;
  errands: Record<string, string>;
  ration_price: number;
  pack: Item[];
  can_draft: boolean;
}

/** Building (app/play/building.py). */
export interface BuildCost {
  gold: number;
  wood: number;
  metal: number;
  workers: number;
  days: number;
}
export interface ShopReport {
  day: number;
  sold: { name: string; qty: number; gold: number }[];
  gold: number;
}
export interface Building {
  id: string;
  type: string;
  name: string;
  level: number;
  label: string;
  max: number;
  text: string;
  work: { to: number; until: number; workers: number; days_left: number } | null;
  next: BuildCost | null;
  next_text: string;
  shop?: { stock: Item[]; markup: number; report: ShopReport[] };
}
export interface Holding {
  id: string;
  kind: "village" | "plot" | "city";
  name: string;
  settlement_id: string;
  hex: [number, number];
  here: boolean;
  cap: number;
  buildings: Building[];
  store: Record<string, number>;
  store_room: number;
  defence: number;
  traffic: number;
}
export interface BuildingView {
  holdings: Holding[];
  here: string | null;
  town: string | null;
  plot_price: number | null;
  site: string;
  ruler: string | null;
  found_cost: number;
  types: { id: string; label: string; plot: boolean; city?: boolean; max: number; first: BuildCost; text: string }[];
  wood: number;
  metal: number;
  workers_free: number | null;
  labour_gold: number;
  staffing: number;
  staff_needed: number;
  pack: Item[];
}

/** Guilds and cities (app/play/guilds.py). */
export interface GuildQuest {
  id: string;
  kind: "deliver" | "muster" | "war";
  text: string;
  renown: number;
  gold: number;
  done: boolean;
}
export interface GuildInfo {
  id: string;
  name: string;
  founded_in: string;
  bank: number;
  vault: Item[];
  manpower: number;
  manpower_free: number;
  log: { day: number; text: string }[];
  renown: number;
  renown_free: number;
  my_rank: string;
  members: { id: string; name: string; rank: string }[];
  can_invite: { id: string; name: string }[];
  quests: GuildQuest[];
  buffs: { id: string; label: string; rank: number; max: number; text: string; cost: number }[];
  city: {
    id: string;
    name: string;
    population: number;
    tax: number;
    tax_max: number;
    happiness: number;
    aim: number;
    income: number;
    defence: number;
  } | null;
}
export interface GuildView {
  guild: GuildInfo | null;
  invites: { id: string; name: string }[];
  found_cost: number;
  town: string | null;
  villages: { id: string; name: string }[];
  pack: Item[];
  idle_people: number;
  manpower_on: boolean;
}

/** Artifacts of Power (app/play/artifacts.py). */
export interface ArtifactEvolution {
  name: string;
  text: string;
  kind: string;
}
export interface ArtifactInfo {
  id: string;
  name: string;
  kind: string;
  description: string;
  equipped: boolean;
  level: number;
  xp: number;
  xp_next: number;
  tier: number;
  next_tier: number | null;
  can_tier: boolean;
  essence_needed: number;
  evolutions: ArtifactEvolution[];
  offer: ArtifactEvolution[] | null;
  boss: boolean;
}
export interface ArtifactsView {
  artifacts: ArtifactInfo[];
  slots: number;
  essence: number;
  can_design: boolean;
  max_level: number;
  tiers: number[];
  world: { boss: string; name: string; slot: string; held: boolean; chance: number; kills: number }[];
}

/** Ships (app/play/ships.py). */
export interface Ship {
  id: string;
  type: string;
  name: string;
  hull: number;
  max_hull: number;
  hex: [number, number] | null;
  active: boolean;
  ready_day: number | null;
  label: string;
  speed: number;
  ocean: boolean;
  crew: number;
  hold: number;
  guns: number;
  ready: boolean;
  repair: number;
}
export interface ShipsView {
  ships: Ship[];
  port: string | null;
  for_sale: { type: string; label: string; speed: number; ocean: boolean; crew: number; hull: number; guns: number; price: number }[];
  shipyard: boolean;
  build: { type: string; label: string; gold: number; wood: number; metal: number; days: number }[];
  sailing: boolean;
  can_sail: string;
  at_sea: boolean;
  crew_needed: number;
}

/** Armies and war (app/play/armies.py). */
export interface ArmyView {
  soldiers: number;
  strength: number;
  commanders: number;
  region: { id: string; name: string; ruler: string | null; garrison: number; ours: boolean } | null;
  ready: boolean;
  battles: { day: number; where: string; foe: string; won: boolean; lost: number; report: string }[];
}

/** Manpower (app/play/manpower.py). */
export interface ManpowerView {
  people: number;
  mercs: number;
  total: number;
  idle: number;
  jobs: { id: string; label: string; n: number }[];
  morale: number;
  leaders: { id: string; name: string; role: string }[];
  command: number;
  stores: { skill: string; name: string; qty: number }[];
  costs: { wages: number; mercs: number; food: number };
  recruit_cost: number;
  merc_cost: number;
  room_today: number;
  town: string | null;
  captives: string[];
  people_here: { id: string; name: string; role: string; affinity: number; leads: boolean; willing: boolean }[];
  convince_at: number;
}

/** Mounts (app/play/mounts.py): mounts are items of kind "mount". */
export interface MountItem extends Item {
  speed: number;
  mythic?: boolean;
  stabled_at?: string;
  stable?: string | null;
  sell?: number;
  rent?: number;
}

export interface MountsView {
  mounts: MountItem[];
  horns: Item[];
  pace: number;
  town: string | null;
  stable_here: boolean;
  for_sale: MountItem[];
  owed: number;
  mythic: { id: string; name: string; description: string; region: string; level: number; won: boolean } | null;
  mythic_known: { name: string; region: string; level: number; hex: [number, number] }[];
}

/** A party left grinding while its players are away, and afterwards its report. */
export interface AwayRun {
  status: "active" | "done";
  spot: string;
  name: string;
  began: number | null;
  until: number | null;
  fights: number;
  won: number;
  bosses: number;
  wells: number;
  xp: number;
  gold: number;
  items: { name: string; rarity: Rarity; hero: string }[];
  reason: string;
}

/** Where a quest points: a town, place or region, named by the DM, the giver's home, or the player. */
export interface QuestMarkerPlace {
  place_id: string;
  place: string;
  hex: [number, number];
  source: "dm" | "giver" | "player";
}

export interface QuestMarker extends QuestMarkerPlace {
  quest_id: string;
  title: string;
  status: "offered" | "active";
}

export interface Entity {
  id: string;
  kind: string;
  name: string;
  data: Record<string, unknown>;
  image_path: string | null;
}

/** A class the player is making for their hero: the same fields the world's classes have. */
export interface ClassForm {
  name: string;
  description: string;
  role: string;
  key_ability: string;
  uses_magic: boolean;
  magic_source: string;
  resource_name?: string;
  features: { name: string; description: string }[];
  gimmick?: string;
  gimmick_word?: string;
  gimmick_lanes?: string[];
}

export interface LoreEntry {
  id: string;
  title: string;
  category: string;
  body: string;
  entity_id: string | null;
  source: "generated" | "player" | "expanded";
  discovered: boolean;
  tags: string[];
  created_at: number;
  updated_at: number;
  revisions: number;
  how_it_plays?: string;
}

export interface LoreRevision {
  id: number;
  title: string;
  category: string;
  body: string;
  source: LoreEntry["source"];
  saved_at: number;
}

export interface LoreDraft {
  title: string;
  body: string;
}

export interface CharacterOptions {
  ruleset: string;
  races: Entity[];
  classes: Entity[];
  alignments: string[];
  abilities: string[];
  skills: Record<string, string>;
  skill_choices: number;
  standard_array: number[];
  point_buy: { budget: number; costs: Record<string, number> };
  gimmicks?: GimmickPreview[];
}

/** A deck gimmick as the hero creator shows it. */
export interface GimmickPreview {
  id: string;
  name: string;
  blurb: string;
  resource: string;
  roles: string[];
  lanes: Record<string, string>;
  starters: { name: string; cost: string; text: string }[];
}

export interface DiceRoll {
  expression: string;
  rolls: number[];
  kept: number[];
  modifier: number;
  total: number;
  detail: string;
}

export type AbilityMethod = "standard_array" | "point_buy" | "roll";

export interface CharacterChoices {
  name: string;
  pronouns: string;
  race_id: string;
  class_id: string;
  alignment: string;
  method: AbilityMethod;
  base_scores: Record<string, number>;
  roll_id: string | null;
  skills: string[];
  appearance: string;
  personality: string;
  backstory: string;
  gimmick?: string | null;
}

export interface Item {
  bell_roll?: { ward: number; guard: number; origin: string };
  id: string;
  base: string;
  kind: "weapon" | "armor" | "shield" | "cape" | "ring" | "earring" | "amulet" | "belt" | "mount" | "horn" | "consumable" | "gear" | "scroll" | "material";
  name: string;
  type_label: string;
  rarity: Rarity;
  /** A light weapon carried in the off hand. */
  offhand?: boolean;
  /** A hand-made unique item (unique capes). */
  signature?: string;
  /** Legendary and unique items bind to the hero who found them: they can't be traded. */
  bound?: string;
  /** A scroll's card and its rules text. */
  card?: GameCard;
  card_text?: string;
  description: string;
  qty: number;
  equipped: boolean;
  bonus: number;
  price: number;
  source: string;
  damage?: string;
  props?: string[];
  ac?: number;
  dex_cap?: number | null;
  training?: string;
  heal?: string;
  /** Level needed to equip (gear only; missing on older items means 1). */
  level?: number;
  /** Which slot a worn item is in (weapon, offhand, armor, cape, ring1, ring2, earring1, earring2, amulet, belt). */
  slot?: string;
  /** An accessory's feats. */
  feats?: { name: string; text: string }[];
}

export interface Shop {
  settlement_id: string;
  settlement: string;
  name: string;
  keeper: string | null;
  tier: number;
  stocked_day: number;
  items: Item[];
  specials_written: boolean;
  can_write_specials: boolean;
  sell_prices: Record<string, number>;
  terms?: { affinity: number; tier: string; buy: number; sell: number; haggled?: boolean; deal?: number; times?: number; conditions?: string[] };
  /** Supply and demand here: what the land makes cheaply and what is scarce. */
  goods?: { good: string; name: string; factor: number; note: string }[];
  coin?: string;
}

/** A host backup of the whole world (see app/play/saves.py). */
export interface Backup {
  id: string;
  kind: "daily" | "recent" | "before_restore";
  name: string;
  created_at: number;
  day: number;
  heroes: { name: string; level: number }[];
}

export interface Standing {
  id: string;
  name: string;
  kind: "npc" | "faction" | "settlement";
  affinity: number;
  tier: string;
  notoriety: number;
  fame: string;
  history: { day: number; change: number; note: string }[];
  title?: string | null;
  wanted?: boolean;
  fine?: FineTerms | null;
}

export interface FineTerms {
  cost: number;
  after: number;
  ready: boolean;
  next_day: number;
}

export type WorldPace = "still" | "slow" | "normal" | "fast";
export type FogSharing = "party_guild" | "everyone";

export interface NewsItem {
  day: number;
  kind: string;
  text: string;
  about: string[];
}

export interface RaidMarker {
  town_id: string;
  name: string;
  hex: [number, number];
  due: number;
  by: string;
  here?: boolean;
}

export interface ChronicleEntry {
  id: number;
  kind: string;
  text: string;
  day: number | null;
  hex: [number, number] | null;
  hero_id: string | null;
}

export interface WorldOverview {
  day: number;
  settings: { world_pace: WorldPace; offscreen_fall: boolean; fog_sharing?: FogSharing };
  raids: RaidMarker[];
  news: NewsItem[];
  wars: { a: string; b: string; a_name: string; b_name: string; since: number }[];
  factions: { id: string; name: string; power: number }[];
  towns: {
    id: string;
    name: string;
    prosperity: number;
    status: "standing" | "ruined";
    ruler: string | null;
    effects: { kind: string; label: string; until: number }[];
  }[];
}

export interface Title {
  id: string;
  faction: string;
  title: string;
  affinity: number;
}

export interface Wanted {
  id: string;
  name: string;
  kind: "faction" | "settlement";
  affinity: number;
}

export interface CompanionInfo {
  status: "candidate" | "active" | "benched" | "left" | "parted";
  voice: string;
  goal: string;
  likes: string[];
  dislikes: string[];
  pitch: string;
  approval: number;
  warned: boolean;
  bonds?: Record<string, number>;
}

/** What one ability does in a card fight (cards.abilities.describe). */
export interface InFight {
  ability: string;
  label: string;
  mod: number;
  cards: string;
  card_bonus: number;
  stat: string;
  resist: number;
}

export interface Character {
  vesper?: { ore: number; hunts: number; clears: number; silver: number; last?: string; mine_at?: number };
  skill_xp?: Record<string, number>;
  id: string;
  in_fights?: InFight[];
  /** Sent with the sheet and companion lists: see PlayState.card_power. */
  card_power?: number | null;
  owner: string;
  account_id?: string;
  player_name?: string;
  mine?: boolean;
  adventure?: { turn: number; over: boolean; mode: string } | null;
  name: string;
  pronouns: string;
  alignment: string;
  level: number;
  xp: number;
  race: { id: string; name: string };
  class: { id: string; name: string };
  subclass?: { id: string; name: string } | null;
  abilities: Record<string, { base: number; bonus: number; increase?: number; score: number; mod: number }>;
  proficiency_bonus: number;
  hit_die: number;
  max_hp: number;
  hp: number;
  armor_class: number;
  initiative: number;
  speed: number;
  size: string;
  saving_throws: Record<string, number>;
  save_proficiencies: string[];
  skills: Record<string, number>;
  skill_proficiencies: string[];
  passive_perception: number;
  armor_training: string;
  features: { name: string; description: string; source: string }[];
  gold: number;
  appearance: string;
  personality: string;
  backstory: string;
  location: { settlement_id: string | null; hex: [number, number] | null };
  inventory: Item[];
  companion?: CompanionInfo;
  /** In play only: deed kinds the companion likes/dislikes, and the bond card they lend. */
  deeds?: { likes: string[]; dislikes: string[] };
  bond_card?: "uncommon" | "rare" | null;
  dead?: boolean;
  leveling?: Leveling;
  powers?: Power[];
  resources?: Resources;
}

export interface Power {
  id: string;
  name: string;
  level: number;
  kind: "spell" | "technique";
  effect: "attack" | "blast" | "heal" | "shield" | "strike" | "utility";
  tier: number;
  area: boolean;
  description: string;
  summary: string;
}

export interface Resources {
  /** Focus: full at the start of every fight; tier 1-2 abilities spend one per tier. */
  focus?: { name: string; points: number; max: number };
  /** Limited uses left (tier 3+ abilities), back when the hero makes camp. */
  uses?: Record<string, number>;
  uses_max?: Record<string, number>;
}

export interface Leveling {
  level: number;
  xp: number;
  xp_this: number;
  xp_next: number | null;
  pending: number;
  max_level: number;
  subclass_due?: boolean;
}

/** A subclass as the chooser shows it, or as the player writes it (abilities without numbers). */
export interface SubclassForm {
  id?: string;
  name: string;
  description: string;
  features: { name: string; description: string }[];
  abilities: BookAbility[];
  mine?: boolean;
}

export interface SubclassOptions {
  due: boolean;
  /** Rank the subclass comes at (abilities' "level" counts in ranks); hero_level is the real level. */
  level: number;
  hero_level?: number;
  class: { id: string; name: string };
  current: { id: string; name: string } | null;
  max_tier: Record<string, number>;
  effects: Power["effect"][];
  conditions: string[];
  subclasses: SubclassForm[];
}

export interface Knack {
  id: string;
  name: string;
  text: string;
  picks: number;
  max: number;
}

export interface LevelPreview {
  status: Leveling;
  next: {
    level: number;
    hit_die: number;
    hp_average: number;
    hp_roll_range: [number, number];
    proficiency_bonus: number;
    increase: boolean;
    features: { name: string; description: string; source: string }[];
    powers: { name: string; description: string; kind: string }[];
    resources: string;
    /** What this level brings (every level brings something). */
    step: { kind: "rank" | "upgrade" | "knack" | "forge"; text: string };
    /** On a knack level: the knacks to pick from. */
    knacks: Knack[];
  } | null;
}

export interface PendingCheck {
  skill: string;
  label: string;
  dc: number;
  reason: string;
  mode: "normal" | "advantage" | "disadvantage";
  modifier: number;
  hero?: string;
  name?: string;
  /** What failing costs (shown before the hero starts) and the score to reach. */
  stake?: { kind: "hp" | "gold" | "time"; amount: number; text: string };
  target?: number;
}

/** A story delve: 3-6 steps at a grind spot, paid out at the end. */
export interface DelveStep {
  kind: "check" | "choice" | "fight";
  state: "ahead" | "open" | "passed" | "failed" | "chose" | "won" | "lost";
  skill?: string;
  dc?: number;
  reason?: string;
  options?: string[];
  boss?: boolean;
  harder?: number;
}

export interface Delve {
  spot: string;
  name: string;
  region: string;
  level: number;
  steps: DelveStep[];
  at: number;
  bold: number;
  cleared: number;
  over: boolean;
  current: DelveStep | null;
}

/** A skill check played with the hero's deck: 3 rounds, draw 4, play up to 2. */
export interface Challenge {
  label: string;
  ability: string;
  dc: number;
  reason: string;
  mode: PendingCheck["mode"];
  name: string;
  target: number;
  score: number;
  bonus: number;
  round: number;
  rounds: number;
  play: number;
  extra: number;
  stake: NonNullable<PendingCheck["stake"]>;
  hand: { uid: string; name: string; type: string; cost: number; ability: string; points: number }[];
  log: { round: number; cards: string[]; luck: number; points: number }[];
  left: number;
}

export interface PartyHero {
  id: string;
  name: string;
  level: number;
  hp: number | null;
  max_hp: number | null;
  account_id: string;
  online: boolean;
  class: string;
  race: string;
  /** Card power, for party members. */
  card_power?: number | null;
  hex?: [number, number] | null;
  party?: string | null;
}

export interface Gathering {
  deadline: number;
  actions: { hero: string; name: string; text: string }[];
  waiting_for: string[];
}

export interface PartyRoster {
  id: string | null;
  me?: string;
  leader?: string;
  members: PartyHero[];
  here: PartyHero[];
  invite: { party: string; from: string; from_name: string; at: number } | null;
  room: number;
  max_size?: number;
  gathering?: Gathering | null;
}

export type MessageKind = "dm" | "player" | "roll" | "combat" | "travel" | "rest" | "discovery" | "loot" | "trade" | "companion" | "companion_joined" | "companion_left" | "companion_warn" | "companion_mood" | "reputation" | "level" | "power" | "quest" | "camp" | "news" | "party" | "chat" | "skill" | "relic" | "pet" | "mount";

export interface PlayMessage {
  id: number;
  turn: number;
  kind: MessageKind;
  text: string;
  data: Record<string, any>;
}

/** A status on someone in a card fight: stacks and what it does. */
export interface CardStatus {
  name: string;
  stacks: number;
  text: string;
  kind?: "buff" | "debuff";
}

export interface CardIntent {
  kind: string;
  amount?: number;
  target?: string;
  status?: string;
  stacks?: number;
}

/** A card in this player's hand, with whether it can be played now and at whom. */
export interface HandCard extends GameCard {
  uid: string;
  playable: boolean;
  why: string;
  targets: string[];
  powered: boolean;
  /** What it costs right now (discounts; an X card takes every Action left). */
  cost_now?: number;
  /** Omens: seen before it was drawn, so it hits and guards harder. */
  _foretold?: boolean;
}

export interface CardFighter {
  id: string;
  name: string;
  side: "party" | "foe";
  hp: number;
  max_hp: number;
  guard: number;
  ward: number;
  row: "front" | "back";
  out: string;
  statuses: CardStatus[];
  // foes
  threat?: string;
  intent?: CardIntent | null;
  intent_text?: string;
  /** The viewing hero's chance to shake off the status the foe's next move puts on them. */
  resist?: { status: string; save: string; chance: number } | null;
  shaken?: boolean;
  traits?: { id: string; name: string; text: string }[];
  art?: string[] | null;
  // heroes
  controlled?: "player" | "ai";
  character_id?: string | null;
  actions?: number;
  ready?: boolean;
  hand_size?: number;
  draw_size?: number;
  discard_size?: number;
  faded_size?: number;
  belt?: { item_id: string; name: string; heal: number }[];
  hand?: HandCard[];
  resources?: Resources;
  // companions and helpers the game plays
  order?: CompanionOrder;
  focus_id?: string | null;
  plan?: { card: string; target: string | null }[];
  helper?: boolean;
  /** Their class's deck gimmick and how it stands this fight. */
  gimmick?: GimmickWidget & { id: string; name: string };
  /** A bound servant: the id of the hero it serves. */
  minion?: string;
}

/** What a gimmick shows in a fight (cards/gimmicks view()). */
export type GimmickWidget =
  | { kind: "counter"; label: string; value: number; max: number; note?: string }
  | { kind: "minion"; label: string; name: string; hp: number; max_hp: number; rank: number; fallen: boolean }
  | { kind: "foe_marks"; label: string; marks: { id: string; name: string; stacks: number; hp: number; text?: string }[] }
  | { kind: "toggle"; label: string; value: string; options: string[]; note?: string }
  | { kind: "meter"; label: string; value: number; max: number; mark?: number; note?: string }
  | { kind: "slots"; label: string; max: number; slots: { name: string; left: number; text: string }[] }
  | { kind: "dice"; label: string; dice: number[] }
  | { kind: "peek"; label: string; cards: { name: string; foretold: boolean }[]; foretold_in_hand: number };

/** Growth a gimmick keeps between fights (a thrall's Bond, a Regalia's forge). */
export interface GimmickGrowth {
  label: string;
  rank: number;
  cap: number;
  points: number;
  next: number | null;
  unit?: string;
  text: string;
  riders?: { id: string; text: string }[];
  offer?: { id: string; text: string }[];
}

/** The hero's deck gimmick on the deck screen, and the ones they may switch to. */
export interface GimmickInfo {
  id: string | null;
  name?: string;
  resource?: string;
  blurb?: string;
  lanes?: Record<string, string>;
  growth?: GimmickGrowth | null;
  choices: { id: string; name: string; blurb: string }[];
  chosen?: string | null;
  class_lanes?: string[];
  how?: string;
  twist?: { id: string; text: string } | null;
}

/** A card fight as this player sees it. */
export interface CardFightState {
  id: string;
  kind: "cards";
  round: number;
  status: "active" | "victory" | "defeat" | "fled";
  shaken: boolean;
  difficulty: Difficulty;
  xp: number;
  me: string | null;
  fighters: CardFighter[];
  phase_started?: number;
  turn_seconds?: number;
  /** A fight at sea (app/play/naval.py): which enemy ships can be boarded now. */
  naval?: { kind: "pirates" | "navy" | "beast"; by?: string | null; boardable: string[] };
}

export type CardMoveKind = "play" | "end" | "flee" | "surrender" | "belt";

export interface LootShare {
  id: string;
  item: Item;
  claims: Record<string, "need" | "pass">;
  deadline: number;
}

/** A quest step. Kinds other than "other" are ticked off by the game itself. */
export interface QuestStep {
  text: string;
  done: boolean;
  kind?: "go" | "defeat" | "deliver" | "speak" | "other";
  target?: string;
}

export interface BoardJob {
  id: string;
  kind: "bounty" | "delivery" | "errand";
  title: string;
  giver: string;
  summary: string;
  steps: QuestStep[];
  size: Quest["size"];
  reward: { xp: number; gold: number };
  taken: boolean;
  parcel?: string;
}

export interface Quest {
  id: string;
  title: string;
  giver: string;
  giver_id: string | null;
  summary: string;
  objectives: QuestStep[];
  size: "small" | "medium" | "large";
  reward: { xp: number; gold: number };
  status: "offered" | "active" | "completed" | "failed" | "abandoned";
  job_id?: string;
  day_offered: number;
  day_closed: number | null;
  marker?: QuestMarkerPlace | null;
}

export type CompanionOrder = "free" | "focus" | "hold";

export type Difficulty = "story" | "normal" | "hard";

/** The world's clock: a game day per real hour, running while someone is in the world. */
export interface WorldClock {
  day: number;
  seconds?: number;
  time?: string;
  part?: string;
  real_seconds_per_day?: number;
}

export interface PlayState {
  at_vesperfall?: boolean;
  active: boolean;
  adventure?: string;
  players?: { id: string; name: string; level: number; hp: number; max_hp: number; armor_class: number; card_power?: number | null }[];
  gathering?: Gathering | null;
  play: {
    character_id: string;
    turn: number;
    mode: "explore" | "combat";
    pending_check: PendingCheck | null;
    challenge?: Challenge | null;
    delve?: Delve | null;
    vesper?: {
      clue?: boolean; revision?: number; notice?: string;
      run?: { stage: string; gold: number; cards: string[]; offer: string[]; route?:string };
    };
    suggestions: string[];
    difficulty?: Difficulty;
    permadeath?: boolean;
    over?: boolean;
    loot?: LootShare[];
    grind?: { spot: string; name: string; streak: number; well: boolean; won: number } | null;
    away?: AwayRun | null;
  } | null;
  character: (Character & { class_role?: string }) | null;
  combat: CardFightState | null;
  companions: Character[];
  benched?: Character[];
  candidate: Character | null;
  party: { hex: [number, number] } | null;
  clock: WorldClock;
  journey?: Journey | null;
  /** Add-on rulesets this world has on (manpower, building...). */
  addons?: string[];
  /** Gold gained or lost per game day, with the breakdown, and rations per travel day. */
  upkeep?: {
    net: number;
    lines: { label: string; amount: number }[];
    coin: string;
    /** Rations the party eats a travel day, how many the hero carries, and how many days that lasts. */
    rations: number;
    rations_held?: number;
    days_of_food?: number;
    /** Hungry stacks (10% less max HP each). */
    hungry?: number;
    note: string;
  } | null;
  long_rest_ready?: boolean;
  short_rests_left?: number;
  leveling: Leveling | null;
  /** The playing hero's card power (average strength of their active deck; a new hero is about 100). */
  card_power?: number | null;
  recap: string | null;
  quests: Quest[];
  titles?: Title[];
  wanted?: Wanted[];
  news_count?: number;
  messages: PlayMessage[];
}

export interface RoutePreview {
  path: [number, number][];
  cost: number;
  days: number;
  regions: string[];
  destination: string | null;
  secs?: number;
}

export type Reasoning = "off" | "low" | "medium" | "high" | "on" | "auto";

export interface ModelProfile {
  model: string;
  context_length: number;
  temperature: number;
  max_tokens: number;
  reasoning: Reasoning;
}

export interface ServerSettings {
  max_players: number;
  lift_cap: boolean;
  local_is_host: boolean;
  allow_lan: boolean;
  invite_days: number;
  action_window_s: number;
  turn_timer_s: number;
}

export interface AppSettings {
  server: ServerSettings;
  llm: {
    base_url: string;
    api_token: string | null;
    manage_models: boolean;
    two_machines?: boolean;
    request_timeout_s: number;
    max_retries: number;
    worldgen: ModelProfile;
    dm: ModelProfile;
    parallel: number;
    fake: boolean;
    thinking: Record<ThinkingJob, Thinking>;
    art_model: "worldgen" | "dm" | "off";
  };
}

export type ThinkingJob = "worldgen" | "drafts" | "names" | "art" | "play";
export type Thinking = "model" | Reasoning;

export interface ArtBench {
  model: string;
  results: { thinking: Thinking; passed: number; failed: number; seconds: number }[];
  chosen: Thinking;
}

export interface LLMStatus {
  mode: "fake" | "lmstudio";
  reachable: boolean;
  error?: string;
  models: { key: string; display_name: string; params?: string | null; loaded: boolean | null }[];
  profiles: Record<string, { configured: string; resolved: string | null }>;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

// ---- card fights ----------------------------------------------------------------

export type Rarity = "common" | "uncommon" | "rare" | "epic" | "legendary" | "unique";

/** A passive from a cape, ring, amulet or unique gear: works by itself in every card fight. */
export interface Passive {
  kind: "ward_start" | "might_start" | "guard_first" | "draw_first";
  n: number;
  source: string;
  text: string;
}

export interface GameCard {
  id: string;
  key: string;
  name: string;
  flavour: string;
  type: "attack" | "guard" | "spell" | "technique" | "gambit" | "junk";
  cost: number;
  target: string;
  keywords: string[];
  tier: number;
  upgraded: boolean;
  text: string;
  active?: boolean;
  /** Set on cards that come from gear. */
  rarity?: Rarity;
  /** Its picture (rows of ASCII), null while it's being drawn; absent where views don't carry one. */
  art?: string[] | null;
  /** An X card spends every Action left; its numbers are multiplied by X. */
  x?: boolean;
  /** HP paid to play it. */
  hp_cost?: number;
  /** Alignment leans: offers favour cards that match the hero's alignment. */
  align?: ("lawful" | "chaotic" | "good" | "evil")[];
}

export interface DeckView {
  cards: GameCard[];
  active: number;
  min: number;
  max: number;
  belt: { item_id: string; name: string; heal: number }[];
  hp: number;
  max_hp: number;
  actions: number;
  hand: number;
  row: "front" | "back";
  passives: Passive[];
  /** The average strength of the active deck; a new hero is about 100. */
  card_power: number;
  /** Statuses that stayed on the hero after a fight, until a rest. */
  lingering?: { name: string; until: "short" | "long"; checks: number; text: string }[];
  gimmick?: GimmickInfo | null;
}

/** The playing hero's deck and where they may change it (card fights). */
export interface DeckInfo extends DeckView {
  where: { edit: boolean; camp: boolean; trainer: boolean; town: string | null; why: string };
  camp_upgrade_left: boolean;
  /** Free upgrades levels gave (two a rank), usable anywhere but a fight. */
  free_upgrades?: number;
  /** Knacks taken on level-ups. */
  knacks?: Knack[];
  prices: { upgrade: number; remove: number };
  gold: number;
  rewards?: CardRewards;
}

/** Every card a hero can be offered (their gimmick's and the neutral library). */
export interface CardLibrary {
  gimmick: string | null;
  cards: { key: string; name: string; type: GameCard["type"]; cost: number; rarity: Rarity; text: string; group: "gimmick" | "neutral" | "class"; lane: string; class_lane: boolean; owned: boolean }[];
}

/** Card rewards waiting for the hero: 1-of-3 offers, and cards of their own to make. */
export interface CardRewards {
  offers: { id: string; source: string; from: string; cards: GameCard[] }[];
  forges: number;
  trainer_price: number;
}

export type DeckAction = "choose" | "camp" | "upgrade" | "remove" | "salvage" | "gimmick" | "rider" | "pick" | "pass" | "swap" | "train" | "level_upgrade";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "The game server isn't running. Start it with start.bat.");
  }
  if (!resp.ok) {
    let message = `${resp.status} ${resp.statusText}`;
    try {
      const body = await resp.json();
      // Signed out, or the server filled up: let the app show the login page.
      if (body.code === "login" || body.code === "full") window.dispatchEvent(new CustomEvent("auth-changed"));
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new ApiError(resp.status, message);
  }
  return resp.status === 204 ? (undefined as T) : resp.json();
}

// ---- the world editor ----------------------------------------------------------

export interface EditorField {
  key: string;
  label: string;
  type: "text" | "long" | "int" | "bool" | "select" | "list" | "objects" | "ref" | "refs";
  options?: string[];
  ref?: string;
  required?: boolean;
  min?: number;
  max?: number;
  max_items?: number;
  item?: EditorField[];
}

export interface EditorSchema {
  kinds: string[];
  fields: Record<string, EditorField[]>;
}

export interface EditRecord {
  id: number;
  action: "update" | "create" | "delete" | "map" | "settings";
  target: string;
  label: string;
  saved_at: number;
}

export interface LinkIssue {
  id: string;
  entity_id: string;
  entity_name: string;
  kind: string;
  field: string;
  message: string;
  fixes: { label: string }[];
}

const json = (body: unknown) => ({ body: JSON.stringify(body) });

// ---- a class's ability book ------------------------------------------------------

/** One ability as the book shows and edits it. Numbers come back in ``summary``. */
export interface BookAbility {
  id?: string;
  name: string;
  level: number;
  kind?: "spell" | "technique";
  effect: Power["effect"];
  tier: number;
  area: boolean;
  condition: string | null;
  description: string;
  summary?: string;
}

export interface AbilityBook {
  class: { id: string; name: string; role: string; key_ability: string };
  generated: boolean;
  /** Rank (1-10) the subclass comes at; subclass_hero_level is the hero level. */
  subclass_level?: number;
  subclass_hero_level?: number;
  subclasses?: SubclassForm[];
  ruleset: string;
  hero_level: number | null;
  /** The hero's rank: ability "level" fields count in ranks (five hero levels each). */
  hero_rank?: number | null;
  abilities: BookAbility[];
  /** Focus at ranks 1, 5 and 10 (every class). */
  pool?: { name: string; by_level: Record<string, number> } | null;
  limits: {
    max_tier: Record<string, number>;
    effects: Power["effect"][];
    area_effects: string[];
    conditions: string[];
    condition_effects: string[];
    max_abilities: number;
    full_caster: boolean;
  };
}

const bookUrl = (w: string, classId: string) => `/api/worlds/${w}/classes/${encodeURIComponent(classId)}/abilities`;

export const abilityBook = {
  get: (w: string, classId: string, characterId?: string) =>
    call<AbilityBook>(bookUrl(w, classId) + (characterId ? `?character_id=${encodeURIComponent(characterId)}` : "")),
  generate: (w: string, classId: string) => call<AbilityBook>(bookUrl(w, classId) + "/generate", { method: "POST" }),
  check: (w: string, classId: string, abilities: BookAbility[]) =>
    call<{ abilities: BookAbility[] }>(bookUrl(w, classId) + "/check", { method: "POST", ...json({ abilities }) }),
  save: (w: string, classId: string, abilities: BookAbility[]) =>
    call<AbilityBook>(bookUrl(w, classId), { method: "PUT", ...json({ abilities }) }),
  draft: (w: string, classId: string, guidance: string) =>
    call<{ abilities: BookAbility[] }>(bookUrl(w, classId) + "/draft", { method: "POST", ...json({ guidance }) }),
};

// ---- reviewing world creation step by step ------------------------------------------

export type JsonSchema = {
  type?: string;
  enum?: string[];
  $ref?: string;
  anyOf?: JsonSchema[];
  items?: JsonSchema;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  description?: string;
  title?: string;
  minimum?: number;
  maximum?: number;
  minItems?: number;
  maxItems?: number;
  $defs?: Record<string, JsonSchema>;
};

export interface ReviewPart {
  key: string;
  label: string;
  data: Record<string, unknown>;
  list: string | null;
  can_add: boolean;
  min_items: number;
  schema: JsonSchema;
}

export interface CensusData {
  continents: {
    index: number;
    name: string;
    levels?: [number, number];
    endgame?: boolean;
    rows: { kind: string; label: string; have: number; want: number }[];
    regions: { name: string; settlements: number; points: number; plants: number; animals: number; foes: number; ruler: string | null }[];
    short: string[];
  }[];
}

export interface ReviewState {
  step: string;
  label: string;
  index: number;
  total: number;
  steps: { key: string; label: string; state: "done" | "current" | "later" }[];
  parts: ReviewPart[];
  map: boolean;
  guidance: string;
  reviewing: boolean;
  balance?: {
    ok: boolean;
    failures: string[];
    notes: string[];
    rounds: number;
    opinion: { verdict: string; notes: string; kept: boolean } | null;
    labels: Record<string, string>;
  } | null;
  checks?: { kept: { name: string; like: string; text: string; price: number }[]; notes: string[] } | null;
  census?: CensusData | null;
}

export const review = {
  get: (w: string) => call<ReviewState>(`/api/worlds/${w}/review`),
  save: (w: string, part: string, data: Record<string, unknown>) =>
    call<ReviewState>(`/api/worlds/${w}/review/parts/${encodeURIComponent(part)}`, { method: "PUT", ...json({ data }) }),
  remove: (w: string, part: string, index: number) =>
    call<ReviewState>(`/api/worlds/${w}/review/parts/${encodeURIComponent(part)}/${index}`, { method: "DELETE" }),
  rewrite: (w: string, part: string, indices: number[], instructions: string) =>
    call<{ job_id: string }>(`/api/worlds/${w}/review/parts/${encodeURIComponent(part)}/rewrite`, {
      method: "POST",
      ...json({ indices, instructions }),
    }),
  add: (w: string, part: string, description: string) =>
    call<{ job_id: string }>(`/api/worlds/${w}/review/parts/${encodeURIComponent(part)}/add`, { method: "POST", ...json({ description }) }),
  redo: (w: string, instructions: string) => call<{ job_id: string }>(`/api/worlds/${w}/review/redo`, { method: "POST", ...json({ instructions }) }),
  back: (w: string, step: string, redo_later: boolean) =>
    call<ReviewState>(`/api/worlds/${w}/review/back`, { method: "POST", ...json({ step, redo_later }) }),
  rerollMap: (w: string) => call<ReviewState>(`/api/worlds/${w}/review/reroll-map`, { method: "POST" }),
  go: (w: string, stop_reviewing = false) =>
    call<{ job_id: string }>(`/api/worlds/${w}/review/continue`, { method: "POST", ...json({ stop_reviewing }) }),
};

export const editor = {
  schema: () => call<EditorSchema>("/api/editor/schema"),
  update: (w: string, id: string, form: Record<string, unknown>) =>
    call<Entity>(`/api/worlds/${w}/editor/entities/${encodeURIComponent(id)}`, { method: "PATCH", ...json({ form }) }),
  create: (w: string, kind: string, form: Record<string, unknown>) =>
    call<Entity>(`/api/worlds/${w}/editor/entities`, { method: "POST", ...json({ kind, form }) }),
  remove: (w: string, id: string) => call<void>(`/api/worlds/${w}/editor/entities/${encodeURIComponent(id)}`, { method: "DELETE" }),
  history: (w: string, target?: string) =>
    call<EditRecord[]>(`/api/worlds/${w}/editor/history${target ? `?target=${encodeURIComponent(target)}` : ""}`),
  undo: (w: string, editId: number) => call<unknown>(`/api/worlds/${w}/editor/history/${editId}/undo`, { method: "POST" }),
  paint: (w: string, hex: [number, number], brush: number, terrain?: string, regionId?: string) =>
    call<{ edit_id: number | null; changed: number }>(`/api/worlds/${w}/editor/map/paint`, {
      method: "POST",
      ...json({ hex, brush, terrain: terrain ?? null, region_id: regionId ?? null }),
    }),
  move: (w: string, entityId: string, hex: [number, number]) =>
    call<{ edit_id: number }>(`/api/worlds/${w}/editor/map/move`, { method: "POST", ...json({ entity_id: entityId, hex }) }),
  place: (w: string, kind: "settlement" | "poi", name: string, placeKind: string, hex: [number, number]) =>
    call<{ entity: Entity }>(`/api/worlds/${w}/editor/map/place`, { method: "POST", ...json({ kind, name, place_kind: placeKind, hex }) }),
  addRoad: (w: string, fromId: string, toId: string) =>
    call<{ edit_id: number }>(`/api/worlds/${w}/editor/map/roads`, { method: "POST", ...json({ from_id: fromId, to_id: toId }) }),
  removeRoad: (w: string, index: number) => call<{ edit_id: number }>(`/api/worlds/${w}/editor/map/roads/${index}`, { method: "DELETE" }),
  regenerate: (w: string, id: string, guidance: string) =>
    call<{ entity_id: string; kind: string; form: Record<string, unknown> }>(`/api/worlds/${w}/editor/regenerate/${encodeURIComponent(id)}`, {
      method: "POST",
      ...json({ guidance }),
    }),
  links: (w: string) => call<LinkIssue[]>(`/api/worlds/${w}/editor/links`),
  fix: (w: string, issueId: string, choice: number) =>
    call<LinkIssue[]>(`/api/worlds/${w}/editor/links/fix`, { method: "POST", ...json({ issue_id: issueId, choice }) }),
  settings: (w: string, changes: { world_pace?: WorldPace; offscreen_fall?: boolean; skill_pace?: number; fog_sharing?: FogSharing }) =>
    call<WorldSettings>(`/api/worlds/${w}/settings`, { method: "PATCH", ...json(changes) }),
  exportUrl: (w: string) => `/api/worlds/${w}/export`,
  importWorld: (file: File) =>
    call<{ world_id: string; name: string }>("/api/worlds/import", {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/zip" },
    }),
};

export const api = {
  worlds: () => call<WorldSummary[]>("/api/worlds"),
  world: (id: string) => call<WorldDetail>(`/api/worlds/${id}`),
  worldOptions: () =>
    call<{ sizes: Record<string, Record<string, number>>; addons: AddOnInfo[] }>("/api/world-options"),
  createWorld: (settings: WorldSettings) =>
    call<{ world_id: string; job_id: string }>("/api/worlds", { method: "POST", body: JSON.stringify(settings) }),
  resumeWorld: (id: string) => call<{ world_id: string; job_id: string }>(`/api/worlds/${id}/resume`, { method: "POST" }),
  rebuildOptions: (id: string) => call<RebuildOptions>(`/api/worlds/${id}/rebuild`),
  rebuildWorld: (id: string, settings: WorldSettings, parts: Record<string, RebuildChoice>) =>
    call<{ world_id: string; job_id: string; notes: string[] }>(`/api/worlds/${id}/rebuild`, {
      method: "POST",
      body: JSON.stringify({ settings, parts }),
    }),
  deleteWorld: (id: string) => call<void>(`/api/worlds/${id}`, { method: "DELETE" }),
  job: (id: string) => call<Job>(`/api/jobs/${id}`),
  map: (id: string) => call<WorldMap>(`/api/worlds/${id}/map`),
  census: (id: string) => call<CensusData>(`/api/worlds/${id}/census`),
  builder: (id: string) => call<BuilderState>(`/api/worlds/${id}/builder`),
  entities: (worldId: string, kind?: string) =>
    call<Entity[]>(`/api/worlds/${worldId}/entities${kind ? `?kind=${kind}` : ""}`),
  entity: (worldId: string, entityId: string) =>
    call<Entity>(`/api/worlds/${worldId}/entities/${encodeURIComponent(entityId)}`),
  lore: (worldId: string) => call<LoreEntry[]>(`/api/worlds/${worldId}/lore`),
  addLore: (worldId: string, entry: { title: string; category: string; body: string; from_ai: boolean }) =>
    call<LoreEntry>(`/api/worlds/${worldId}/lore`, { method: "POST", body: JSON.stringify(entry) }),
  editLore: (worldId: string, loreId: string, patch: { title?: string; category?: string; body?: string; from_ai?: boolean }) =>
    call<LoreEntry>(`/api/worlds/${worldId}/lore/${encodeURIComponent(loreId)}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteLore: (worldId: string, loreId: string) =>
    call<void>(`/api/worlds/${worldId}/lore/${encodeURIComponent(loreId)}`, { method: "DELETE" }),
  loreRevisions: (worldId: string, loreId: string) =>
    call<LoreRevision[]>(`/api/worlds/${worldId}/lore/${encodeURIComponent(loreId)}/revisions`),
  restoreLore: (worldId: string, loreId: string, revisionId: number) =>
    call<LoreEntry>(`/api/worlds/${worldId}/lore/${encodeURIComponent(loreId)}/restore`, {
      method: "POST",
      body: JSON.stringify({ revision_id: revisionId }),
    }),
  expandLore: (worldId: string, loreId: string, instruction: string) =>
    call<LoreDraft>(`/api/worlds/${worldId}/lore/${encodeURIComponent(loreId)}/expand`, {
      method: "POST",
      body: JSON.stringify({ instruction }),
    }),
  draftLore: (worldId: string, request: string, category: string) =>
    call<LoreDraft>(`/api/worlds/${worldId}/lore/draft`, { method: "POST", body: JSON.stringify({ request, category }) }),
  characterOptions: (worldId: string) => call<CharacterOptions>(`/api/worlds/${worldId}/character-options`),
  rollAbilities: (worldId: string) =>
    call<{ roll_id: string; rolls: DiceRoll[] }>(`/api/worlds/${worldId}/ability-rolls`, { method: "POST" }),
  backstory: (
    worldId: string,
    req: { name: string; pronouns: string; race_id: string; class_id: string; alignment: string; notes: string },
  ) =>
    call<{ backstory: string; appearance: string; personality: string }>(`/api/worlds/${worldId}/backstory`, {
      method: "POST",
      body: JSON.stringify(req),
    }),
  draftClass: (worldId: string, concept: string) =>
    call<{ form: ClassForm }>(`/api/worlds/${worldId}/classes/draft`, { method: "POST", body: JSON.stringify({ concept }) }),
  createClass: (worldId: string, form: ClassForm) =>
    call<Entity>(`/api/worlds/${worldId}/classes`, { method: "POST", body: JSON.stringify({ form }) }),
  createCharacter: (worldId: string, choices: CharacterChoices) =>
    call<Character>(`/api/worlds/${worldId}/characters`, { method: "POST", body: JSON.stringify(choices) }),
  characters: (worldId: string) => call<Character[]>(`/api/worlds/${worldId}/characters`),
  character: (worldId: string, id: string) => call<Character>(`/api/worlds/${worldId}/characters/${encodeURIComponent(id)}`),
  deck: (worldId: string, id: string) => call<DeckView>(`/api/worlds/${worldId}/characters/${encodeURIComponent(id)}/deck`),
  deleteCharacter: (worldId: string, id: string) =>
    call<void>(`/api/worlds/${worldId}/characters/${encodeURIComponent(id)}`, { method: "DELETE" }),
  play: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play`),
  startPlay: (worldId: string, characterId: string, restart = false, difficulty: Difficulty = "normal", permadeath = false) =>
    call<PlayState>(`/api/worlds/${worldId}/play/start`, {
      method: "POST",
      body: JSON.stringify({ character_id: characterId, restart, difficulty, permadeath }),
    }),
  act: (worldId: string, text: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/act`, { method: "POST", body: JSON.stringify({ text }) }),
  actNow: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/act/now`, { method: "POST" }),
  takeBack: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/act`, { method: "DELETE" }),
  party: (worldId: string) => call<PartyRoster>(`/api/worlds/${worldId}/play/party`),
  partyInvite: (worldId: string, characterId: string) =>
    call<PartyRoster>(`/api/worlds/${worldId}/play/party/invite`, { method: "POST", body: JSON.stringify({ character_id: characterId }) }),
  partyAccept: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/party/accept`, { method: "POST" }),
  partyDecline: (worldId: string) => call<PartyRoster>(`/api/worlds/${worldId}/play/party/decline`, { method: "POST" }),
  partyLeave: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/party/leave`, { method: "POST" }),
  chat: (worldId: string, text: string) =>
    call<{ message: PlayMessage }>(`/api/worlds/${worldId}/play/chat`, { method: "POST", body: JSON.stringify({ text }) }),
  claimLoot: (worldId: string, lootId: string, choice: "need" | "pass") =>
    call<PlayState>(`/api/worlds/${worldId}/play/loot/${encodeURIComponent(lootId)}`, { method: "POST", body: JSON.stringify({ choice }) }),
  others: (worldId: string) => call<PartyHero[]>(`/api/worlds/${worldId}/play/others`),
  artBench: (n = 20) => call<ArtBench>(`/api/llm/bench/art?n=${n}`, { method: "POST" }),
  llmBench: (slots: number) =>
    call<{ rounds: { slots: number; seconds: number; words: number; words_per_s: number }[]; recommended?: number; error?: string }>(
      `/api/llm/bench?slots=${slots}`,
      { method: "POST" },
    ),
  questMarker: (worldId: string, questId: string, placeId: string | null) =>
    call<PlayState>(`/api/worlds/${worldId}/play/quests/${encodeURIComponent(questId)}/marker`, {
      method: "POST",
      body: JSON.stringify({ place_id: placeId }),
    }),
  noticeBoard: (worldId: string) => call<{ town: string | null; jobs: BoardJob[] }>(`/api/worlds/${worldId}/play/board`),
  takeJob: (worldId: string, jobId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/board/${encodeURIComponent(jobId)}`, { method: "POST" }),
  questAction: (worldId: string, questId: string, action: "accept" | "decline" | "abandon") =>
    call<PlayState>(`/api/worlds/${worldId}/play/quests/${encodeURIComponent(questId)}`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  rollCheck: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/roll`, { method: "POST" }),
  vesperPosition:(w:string,x:number,y:number,abbey:boolean)=>
    call<Record<string,[number,number]>>(`/api/worlds/${w}/play/vesperfall/position`, {method:"POST",body:JSON.stringify({x,y,abbey})}),
  vesper: (w:string, action:string, choice:string, revision:number) =>
    call<PlayState>(`/api/worlds/${w}/play/vesperfall`, {method:"POST", body:JSON.stringify({action,choice,revision})}),
  delve: (worldId: string, action: "start" | "next" | "choose" | "leave", option?: number) =>
    call<PlayState>(`/api/worlds/${worldId}/play/delve`, { method: "POST", body: JSON.stringify({ action, option }) }),
  playChallenge: (worldId: string, cards: string[]) =>
    call<PlayState>(`/api/worlds/${worldId}/play/challenge`, { method: "POST", body: JSON.stringify({ cards }) }),
  playDeck: (worldId: string) => call<DeckInfo>(`/api/worlds/${worldId}/play/deck`),
  forgeCard: (worldId: string, prompt: string) =>
    call<GameCard>(`/api/worlds/${worldId}/play/deck/forge`, { method: "POST", body: JSON.stringify({ prompt }) }),
  cardLibrary: (worldId: string) => call<CardLibrary>(`/api/worlds/${worldId}/play/deck/library`),
  keepForged: (worldId: string) => call<DeckInfo>(`/api/worlds/${worldId}/play/deck/forge/keep`, { method: "POST" }),
  changeDeck: (worldId: string, action: DeckAction, opts: { card_id?: string; left_out?: string[] } = {}) =>
    call<DeckInfo>(`/api/worlds/${worldId}/play/deck`, { method: "POST", body: JSON.stringify({ action, ...opts }) }),
  cardMove: (worldId: string, move: CardMoveKind, opts: { uid?: string; target_id?: string | null; index?: number } = {}) =>
    call<PlayState>(`/api/worlds/${worldId}/play/cards`, { method: "POST", body: JSON.stringify({ move, ...opts }) }),
  combatOrder: (worldId: string, allyId: string, order: CompanionOrder, targetId?: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/combat/order`, {
      method: "POST",
      body: JSON.stringify({ ally_id: allyId, order, target_id: targetId ?? null }),
    }),
  useAbility: (worldId: string, abilityId: string, targetId?: string, text = "") =>
    call<PlayState>(`/api/worlds/${worldId}/play/ability`, {
      method: "POST",
      body: JSON.stringify({ ability_id: abilityId, target_id: targetId ?? null, text }),
    }),
  route: (worldId: string, hex: [number, number]) =>
    call<RoutePreview>(`/api/worlds/${worldId}/play/route?col=${hex[0]}&row=${hex[1]}`),
  arrive: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/travel/arrive`, { method: "POST" }),
  travel: (worldId: string, hex: [number, number]) =>
    call<PlayState>(`/api/worlds/${worldId}/play/travel`, { method: "POST", body: JSON.stringify({ hex }) }),
  equip: (worldId: string, itemId: string, equip: boolean, slot?: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/equip`, { method: "POST", body: JSON.stringify({ item_id: itemId, equip, slot }) }),
  useItem: (worldId: string, itemId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/use`, { method: "POST", body: JSON.stringify({ item_id: itemId }) }),
  learnScroll: (worldId: string, itemId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/learn`, { method: "POST", body: JSON.stringify({ item_id: itemId }) }),
  salvage: (worldId: string, itemId: string, into: "gold" | "materials") =>
    call<PlayState>(`/api/worlds/${worldId}/play/salvage`, { method: "POST", body: JSON.stringify({ item_id: itemId, into }) }),
  dropItem: (worldId: string, itemId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/drop`, { method: "POST", body: JSON.stringify({ item_id: itemId }) }),
  shop: (worldId: string) => call<Shop>(`/api/worlds/${worldId}/play/shop`),
  backups: (worldId: string) => call<Backup[]>(`/api/worlds/${worldId}/backups`),
  restoreBackup: (worldId: string, backupId: string) =>
    call<{ restored: Backup; backups: Backup[] }>(`/api/worlds/${worldId}/backups/${backupId}/restore`, { method: "POST" }),
  standing: (worldId: string) => call<Standing[]>(`/api/worlds/${worldId}/play/standing`),
  trade: (worldId: string, action: "buy" | "sell", itemId: string, qty = 1) =>
    call<{ state: PlayState; shop: Shop }>(`/api/worlds/${worldId}/play/shop/${action}`, {
      method: "POST",
      body: JSON.stringify({ item_id: itemId, qty }),
    }),
  haggle: (worldId: string) =>
    call<{ state: PlayState; shop: Shop }>(`/api/worlds/${worldId}/play/shop/haggle`, { method: "POST" }),
  payFine: (worldId: string, entityId: string) =>
    call<{ state: PlayState; standing: Standing[] }>(`/api/worlds/${worldId}/play/standing/fine`, {
      method: "POST",
      body: JSON.stringify({ entity_id: entityId }),
    }),
  shopSpecials: (worldId: string) => call<Shop>(`/api/worlds/${worldId}/play/shop/specials`, { method: "POST" }),
  findCompanion: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/companion/find`, { method: "POST" }),
  recruit: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/companion/recruit`, { method: "POST" }),
  bench: (worldId: string, companionId: string, on: boolean) =>
    call<PlayState>(`/api/worlds/${worldId}/play/companion/bench`, {
      method: "POST",
      body: JSON.stringify({ companion_id: companionId, on }),
    }),
  partWays: (worldId: string, companionId?: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/companion/part`, {
      method: "POST",
      body: JSON.stringify({ companion_id: companionId ?? null }),
    }),
  switchHero: (worldId: string, characterId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/switch`, { method: "POST", body: JSON.stringify({ character_id: characterId }) }),
  live: (worldId: string, after = 0) =>
    call<{ writing: boolean; text: string; messages: PlayMessage[] }>(`/api/worlds/${worldId}/play/live?after=${after}`),
  warm: (role: "dm" | "worldgen" = "dm") =>
    call<{ status: "ready" | "busy" | "error"; seconds: number; error?: string }>(`/api/llm/warm?role=${role}`, { method: "POST" }),
  subclassOptions: (worldId: string) => call<SubclassOptions>(`/api/worlds/${worldId}/play/subclass`),
  draftSubclass: (worldId: string, concept: string) =>
    call<SubclassForm>(`/api/worlds/${worldId}/play/subclass/draft`, { method: "POST", body: JSON.stringify({ concept }) }),
  chooseSubclass: (worldId: string, pick: { subclass_id: string } | { form: SubclassForm }) =>
    call<PlayState>(`/api/worlds/${worldId}/play/subclass`, { method: "POST", body: JSON.stringify(pick) }),
  levelPreview: (worldId: string) => call<LevelPreview>(`/api/worlds/${worldId}/play/level-up`),
  levelUp: (worldId: string, choice: { hp: "average" | "roll"; increases: Record<string, number>; knack?: string }) =>
    call<PlayState>(`/api/worlds/${worldId}/play/level-up`, { method: "POST", body: JSON.stringify(choice) }),
  rest: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/rest`, { method: "POST" }),
  grind: (worldId: string) => call<GrindView>(`/api/worlds/${worldId}/play/grind`),
  grindFight: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/grind/fight`, { method: "POST" }),
  awayStart: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/away`, { method: "POST" }),
  awayStop: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/away`, { method: "DELETE" }),
  awaySeen: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/away/seen`, { method: "POST" }),
  guild: (worldId: string) => call<GuildView>(`/api/worlds/${worldId}/play/guild`),
  guildAct: (worldId: string, body: { action: string; name?: string; target?: string; n?: number; rank?: string }) =>
    call<GuildView>(`/api/worlds/${worldId}/play/guild`, { method: "POST", body: JSON.stringify(body) }),
  building: (worldId: string) => call<BuildingView>(`/api/worlds/${worldId}/play/building`),
  buildingAct: (
    worldId: string,
    body: { action: string; kind?: string; building_id?: string; name?: string; item_id?: string; markup?: number },
  ) => call<BuildingView>(`/api/worlds/${worldId}/play/building`, { method: "POST", body: JSON.stringify(body) }),
  artifacts: (worldId: string) => call<ArtifactsView>(`/api/worlds/${worldId}/play/artifacts`),
  artifactAct: (
    worldId: string,
    body: { action: string; item_id?: string; index?: number; name?: string; slot?: string; description?: string },
  ) => call<ArtifactsView>(`/api/worlds/${worldId}/play/artifacts`, { method: "POST", body: JSON.stringify(body) }),
  navalBoard: (worldId: string, targetId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/naval/board`, { method: "POST", body: JSON.stringify({ target_id: targetId }) }),
  ships: (worldId: string) => call<ShipsView>(`/api/worlds/${worldId}/play/ships`),
  shipAct: (worldId: string, body: { action: string; ship_id?: string; kind?: string; name?: string }) =>
    call<ShipsView>(`/api/worlds/${worldId}/play/ships`, { method: "POST", body: JSON.stringify(body) }),
  army: (worldId: string) => call<ArmyView>(`/api/worlds/${worldId}/play/army`),
  armyAttack: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/army/attack`, { method: "POST" }),
  manpower: (worldId: string) => call<ManpowerView>(`/api/worlds/${worldId}/play/manpower`),
  manpowerAct: (worldId: string, action: string, n = 0, job = "") =>
    call<ManpowerView>(`/api/worlds/${worldId}/play/manpower`, { method: "POST", body: JSON.stringify({ action, n, job }) }),
  manpowerConvince: (worldId: string, npcId: string) =>
    call<ManpowerView>(`/api/worlds/${worldId}/play/manpower/convince`, { method: "POST", body: JSON.stringify({ npc_id: npcId }) }),
  renown: (worldId: string) => call<RenownView>(`/api/worlds/${worldId}/play/renown`),
  renownBuy: (worldId: string, buff: string) =>
    call<RenownView>(`/api/worlds/${worldId}/play/renown`, { method: "POST", body: JSON.stringify({ buff }) }),
  squire: (worldId: string, action: string, itemId = "", qty = 0) =>
    call<RenownView>(`/api/worlds/${worldId}/play/squire`, { method: "POST", body: JSON.stringify({ action, item_id: itemId, qty }) }),
  squirePromote: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/squire/promote`, { method: "POST" }),
  mounts: (worldId: string) => call<MountsView>(`/api/worlds/${worldId}/play/mounts`),
  mountAction: (worldId: string, action: "ride" | "dismount" | "stable" | "buy" | "sell" | "horn", mountId = "") =>
    call<PlayState>(`/api/worlds/${worldId}/play/mounts`, { method: "POST", body: JSON.stringify({ action, mount_id: mountId }) }),
  mythicFight: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/mounts/mythic`, { method: "POST" }),
  pets: (worldId: string) => call<PetsView>(`/api/worlds/${worldId}/play/pets`),
  petTame: (worldId: string, animal: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/pets/tame`, { method: "POST", body: JSON.stringify({ animal }) }),
  petBuy: (worldId: string, saleId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/pets/buy`, { method: "POST", body: JSON.stringify({ sale_id: saleId }) }),
  petManage: (worldId: string, petId: string, action: "activate" | "rest" | "release" | "rename", name = "") =>
    call<PetsView>(`/api/worlds/${worldId}/play/pets/manage`, { method: "POST", body: JSON.stringify({ pet_id: petId, action, name }) }),
  relics: (worldId: string) => call<RelicsView>(`/api/worlds/${worldId}/play/relics`),
  relicSeek: (worldId: string, relicId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/relics/seek`, { method: "POST", body: JSON.stringify({ relic_id: relicId }) }),
  relicGuardian: (worldId: string, relicId: string) =>
    call<PlayState>(`/api/worlds/${worldId}/play/relics/guardian`, { method: "POST", body: JSON.stringify({ relic_id: relicId }) }),
  relicWear: (worldId: string, relicId: string, on: boolean) =>
    call<RelicsView>(`/api/worlds/${worldId}/play/relics/wear`, { method: "POST", body: JSON.stringify({ relic_id: relicId, on }) }),
  relicUse: (worldId: string, power: string, target = "") =>
    call<PlayState>(`/api/worlds/${worldId}/play/relics/use`, { method: "POST", body: JSON.stringify({ power, target }) }),
  raidDefend: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/raid/defend`, { method: "POST" }),
  chronicle: (worldId: string, limit = 30) => call<ChronicleEntry[]>(`/api/worlds/${worldId}/play/chronicle?limit=${limit}`),
  bossFight: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/boss/fight`, { method: "POST" }),
  grindWell: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/grind/well`, { method: "POST" }),
  shortRest: (worldId: string) => call<PlayState>(`/api/worlds/${worldId}/play/short-rest`, { method: "POST" }),
  passTime: (worldId: string, days: number) =>
    call<PlayState>(`/api/worlds/${worldId}/play/pass-time`, { method: "POST", body: JSON.stringify({ days }) }),
  worldNews: (worldId: string) => call<WorldOverview>(`/api/worlds/${worldId}/play/world`),
  settings: () => call<AppSettings>("/api/settings"),
  saveSettings: (s: AppSettings) => call<AppSettings>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
  llmStatus: () => call<LLMStatus>("/api/llm/status"),
  skills: (worldId: string) => call<SkillsView>(`/api/worlds/${worldId}/skills`),
  train: (worldId: string, skill: string, tier: number, minutes: number, away = true) =>
    call<SkillsView>(`/api/worlds/${worldId}/skills/train`, { method: "POST", body: JSON.stringify({ skill, tier, minutes, away }) }),
  stopTraining: (worldId: string) => call<SkillsView>(`/api/worlds/${worldId}/skills/stop`, { method: "POST" }),
  bank: (worldId: string, way: "deposit" | "withdraw", itemId: string, qty?: number) =>
    call<SkillsView>(`/api/worlds/${worldId}/skills/bank/${way}`, { method: "POST", body: JSON.stringify({ item_id: itemId, qty: qty ?? null }) }),
  spots: (worldId: string, col: number, row: number) =>
    call<Spot[]>(`/api/worlds/${worldId}/skills/spots?col=${col}&row=${row}`),
  make: (worldId: string, recipe: string, count: number, away = true) =>
    call<SkillsView>(`/api/worlds/${worldId}/skills/make`, { method: "POST", body: JSON.stringify({ recipe, count, away }) }),
  handIn: (worldId: string, jobId: string) =>
    call<SkillsView>(`/api/worlds/${worldId}/skills/jobs`, { method: "POST", body: JSON.stringify({ job_id: jobId }) }),
  playerTrade: (worldId: string) => call<{ trade: Trade | null; done?: boolean }>(`/api/worlds/${worldId}/play/trade`),
  tradeWith: (worldId: string, heroId: string) =>
    call<{ trade: Trade | null }>(`/api/worlds/${worldId}/play/trade`, { method: "POST", body: JSON.stringify({ character_id: heroId }) }),
  tradeOffer: (worldId: string, tradeId: string, items: { id: string; qty: number }[], gold: number) =>
    call<{ trade: Trade | null }>(`/api/worlds/${worldId}/play/trade/${tradeId}`, { method: "PUT", body: JSON.stringify({ items, gold }) }),
  tradeAccept: (worldId: string, tradeId: string) =>
    call<{ trade: Trade | null; done: boolean }>(`/api/worlds/${worldId}/play/trade/${tradeId}/accept`, { method: "POST" }),
  tradeCancel: (worldId: string, tradeId: string) =>
    call<{ trade: Trade | null }>(`/api/worlds/${worldId}/play/trade/${tradeId}`, { method: "DELETE" }),
  skillNames: (worldId: string) => call<WorldSkill[]>(`/api/worlds/${worldId}/skills/names`),
  renameSkills: (worldId: string, skills: { id: string; name: string; text: string }[]) =>
    call<WorldSkill[]>(`/api/worlds/${worldId}/skills/names`, { method: "PUT", body: JSON.stringify({ skills }) }),
  nameMaterials: (worldId: string) => call<{ materials: Record<string, string[]> }>(`/api/worlds/${worldId}/skills/materials`, { method: "POST" }),
};

export interface WorldSkill {
  id: string;
  name: string;
  text: string;
  group: "gathering" | "making" | "other";
}

export interface TradeSide {
  hero: string;
  name: string;
  items: { id: string; name: string; kind: string; qty: number; rarity: string; stats: string; price: number }[];
  gold: number;
  accepted: boolean;
}

export interface Trade {
  id: string;
  mine: TradeSide;
  theirs: TradeSide;
  expires: number;
}

/** One of the twelve skills, as a hero has it: see app/skills/. */
export interface SkillLevel {
  id: string;
  name: string;
  group: "gathering" | "making" | "other";
  text: string;
  trainable: boolean;
  level: number;
  xp: number;
  next_xp: number;
  pct: number;
}

export interface Training {
  skill: string;
  tier: number;
  label: string;
  product: string;
  started: number;
  until: number;
  next_at: number;
  made: number;
  tries: number;
  xp: number;
  gold: number;
  status: "active" | "stopped";
  reason: string;
  recipe?: string;
  count?: number;
  lost?: number;
}

export interface SkillOption {
  skill: string;
  skill_name: string;
  tier: number;
  label: string;
  product: string;
  need: number;
  ok: boolean;
  why: string;
  seconds: number;
  xp: number;
  chance: number;
}

export interface Recipe {
  recipe: string;
  skill: string;
  skill_name: string;
  tier: number;
  product: string;
  label: string;
  inputs: { name: string; qty: number; have: number }[];
  need: number;
  ok: boolean;
  why: string;
  can_make: number;
  station: string;
  seconds: number;
  xp: number;
  chance: number;
  stats: string;
}

export interface TownJob {
  id: string;
  giver: string;
  guild: boolean;
  text: string;
  item: string;
  qty: number;
  have: number;
  skill: string;
  skill_name: string;
  gold: number;
  xp: number;
  done_by: string | null;
}

export interface BankItem {
  id: string;
  kind: string;
  name: string;
  qty: number;
  price?: number;
}

export interface SkillsView {
  hero: { id: string; name: string };
  skills: SkillLevel[];
  total_level: number;
  training: Training | null;
  here: SkillOption[];
  make: Recipe[];
  jobs: TownJob[];
  guild: boolean;
  fighting: boolean;
  started: boolean;
  pack: { used: number; slots: number };
  inventory: BankItem[];
  bank: { open: boolean; town: string | null; items: BankItem[] };
  materials_named: boolean;
  pace: number;
  now: number;
}

export interface Spot {
  skill: string;
  name: string;
  tier: number;
  spot: string;
  best: string;
  need: number;
}

// ---- accounts: logging in, invites and players ------------------------------------

export interface Account {
  id: string;
  name: string;
  role: "host" | "player";
  has_password: boolean;
  online: boolean;
  last_seen: number | null;
}

export interface Me {
  account: Account | null;
  local: boolean;
  server: { max_players: number | null; online: { id: string; name: string }[]; share_url: string | null };
}

export interface Invite {
  code: string;
  world_id: string;
  created_at: number;
  expires_at: number;
  used_by: string | null;
  used_by_name: string | null;
  used_at: number | null;
  expired: boolean;
}

export interface Member extends Account {
  joined_at: number | null;
  here: boolean;
  characters: string[];
}

export const accounts = {
  me: () => call<Me>("/api/auth/me"),
  login: (name: string, password: string) =>
    call<Me>("/api/auth/login", { method: "POST", body: JSON.stringify({ name, password }) }),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  peekInvite: (code: string) =>
    call<{ world_id: string; world_name: string; tagline: string }>("/api/auth/invite", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  join: (code: string, name: string, password: string) =>
    call<Me & { world_id: string }>("/api/auth/join", { method: "POST", body: JSON.stringify({ code, name, password }) }),
  redeem: (code: string) => call<{ world_id: string }>("/api/auth/redeem", { method: "POST", body: JSON.stringify({ code }) }),
  edit: (changes: { name?: string; password?: string; current_password?: string }) =>
    call<Me>("/api/auth/me", { method: "PATCH", body: JSON.stringify(changes) }),
  members: (worldId: string) => call<{ members: Member[]; invites: Invite[] }>(`/api/worlds/${worldId}/members`),
  invite: (worldId: string) => call<Invite>(`/api/worlds/${worldId}/invites`, { method: "POST" }),
  revoke: (worldId: string, code: string) => call<void>(`/api/worlds/${worldId}/invites/${code}`, { method: "DELETE" }),
  remove: (worldId: string, accountId: string) =>
    call<void>(`/api/worlds/${worldId}/members/${accountId}`, { method: "DELETE" }),
  sendHome: (worldId: string, accountId: string) =>
    call<void>(`/api/worlds/${worldId}/members/${accountId}/kick`, { method: "POST" }),
};

/** What other players' actions sent: see app/events.py. */
export interface WorldEvent {
  kind: "hello" | "changed" | "presence" | "busy" | "live" | "idle" | "queue" | "clock" | "gather" | "party" | "skills" | "trade" | "rewound" | "kicked" | "art";
  clock?: WorldClock;
  gathering?: Gathering | null;
  invited?: string;
  joined?: string;
  left?: string;
  new_day?: boolean;
  at: number;
  who?: string;
  by?: string;
  hero?: string;
  area?: string;
  text?: string;
  label?: string;
  waiting?: number;
  here?: string[];
  events?: { type: string; name?: string; level?: number; reason?: string }[];
  heroes?: string[];
  minutes?: number;
  account?: string;
  /** "live": messages the game settled while the DM writes (this adventure only). */
  messages?: PlayMessage[];
}

/** Listen to a world's live events. Returns a function that stops listening. */
export function listen(worldId: string, onEvent: (e: WorldEvent) => void): () => void {
  if (typeof EventSource === "undefined") return () => {};
  const source = new EventSource(`/api/worlds/${worldId}/events`);
  const kinds: WorldEvent["kind"][] = ["hello", "changed", "presence", "busy", "live", "idle", "queue", "clock", "gather", "party", "skills", "trade", "rewound", "kicked"];
  const handler = (m: MessageEvent) => {
    try {
      onEvent(JSON.parse(m.data));
    } catch {
      /* ignore a garbled event */
    }
  };
  kinds.forEach((k) => source.addEventListener(k, handler as EventListener));
  return () => source.close();
}
