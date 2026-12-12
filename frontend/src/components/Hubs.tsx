// The seven hubs (rework stage 15): Adventure, Hero, Fights, Skills, Town, Holdings and World
// group the game's screens. Hubs open as the hero reaches them.
import type { PlayState } from "../api";

export type Panel =
  | "story"
  | "pack"
  | "shop"
  | "recruit"
  | "standing"
  | "level"
  | "abilities"
  | "quests"
  | "news"
  | "subclass"
  | "skills"
  | "deck"
  | "grind"
  | "relics"
  | "pets"
  | "mounts"
  | "renown"
  | "manpower"
  | "building"
  | "guild"
  | "ships"
  | "artifacts"
  | "builder";

export type HubId = "adventure" | "hero" | "fights" | "skills" | "town" | "holdings" | "world";

export const PANEL_LABEL: Record<Panel, string> = {
  story: "Story",
  pack: "Pack",
  shop: "Shop",
  recruit: "Find a companion",
  standing: "Standing",
  level: "Level up",
  abilities: "Spells and abilities",
  quests: "Quests",
  news: "News",
  subclass: "Subclass",
  skills: "Skills",
  deck: "Deck",
  grind: "Grind spots and delves",
  relics: "Relics",
  pets: "Pets",
  mounts: "Mounts",
  renown: "Renown and chronicle",
  manpower: "Manpower",
  building: "Building",
  guild: "Guild",
  ships: "Ships",
  artifacts: "Artifacts of Power",
  builder: "World builder",
};

export interface Hub {
  id: HubId;
  label: string;
  /** Null when open; otherwise what opens it. */
  locked: string | null;
  panels: { id: Panel; label: string; attention?: boolean }[];
  links?: { href: string; label: string }[];
}

/** The hubs and the screens in each, for the hero as they are now. */
export function hubsFor(state: PlayState, worldId: string, roomForCompanion: boolean): Hub[] {
  const pc = state.character!;
  const level = pc.level ?? 1;
  const over = !!state.play?.over;
  const inTown = !!pc.location?.settlement_id;
  const fighting = !!state.combat;
  const addons = state.addons ?? [];
  const quests = state.quests ?? [];
  const underWay = quests.filter((q) => q.status === "active").length;
  const offer = quests.some((q) => q.status === "offered");
  const p = (id: Panel, label = PANEL_LABEL[id], attention = false) => ({ id, label, attention });
  const hubs: Hub[] = [
    {
      id: "adventure",
      label: "Adventure",
      locked: null,
      panels: [
        p("story"),
        p("quests", `Quests${underWay ? ` (${underWay})` : ""}${offer ? ", an offer waits" : ""}`, offer),
        p("news", inTown ? "News and pass time" : "News of the world"),
      ],
    },
    {
      id: "hero",
      label: "Hero",
      locked: null,
      panels: [
        ...(state.leveling?.pending && !fighting && !over ? [p("level", `Level up to ${(state.leveling?.level ?? level) + 1}`, true)] : []),
        ...(state.leveling?.subclass_due && !state.leveling.pending && !fighting && !over ? [p("subclass", "Choose your subclass", true)] : []),
        ...(!fighting && !over ? [p("deck")] : []),
        p("pack", `Pack (${(pc.inventory ?? []).length})`),
        ...(pc.powers?.length && !fighting && !over ? [p("abilities")] : []),
        p("relics"),
        ...(addons.includes("artifacts_of_power") ? [p("artifacts")] : []),
        p("standing"),
      ],
    },
    {
      id: "fights",
      label: "Fights",
      locked: level >= 2 || (pc.xp ?? 0) > 0 || state.play?.grind ? null : "Opens after your first fight, or at level 2",
      panels: over ? [] : [p("grind")],
    },
    {
      id: "skills",
      label: "Skills",
      locked: level >= 3 ? null : "Opens at level 3",
      panels: [p("skills")],
    },
    {
      id: "town",
      label: "Town",
      locked: inTown || level >= 2 ? null : "Opens in your first settlement, or at level 2",
      panels: [
        ...(inTown && !fighting && !over ? [p("shop")] : []),
        ...(inTown && !fighting && !over && roomForCompanion
          ? [p("recruit", state.candidate ? `Talk to ${state.candidate.name}` : "Find a companion")]
          : []),
        p("renown"),
        p("pets"),
        p("mounts"),
      ],
    },
    {
      id: "holdings",
      label: "Holdings",
      locked: level >= 10 ? null : "Opens at level 10",
      panels: [
        ...(addons.includes("building") ? [p("guild"), p("building")] : []),
        ...(addons.includes("manpower") ? [p("manpower")] : []),
      ],
    },
    {
      id: "world",
      label: "World",
      locked: null,
      panels: [...(over ? [] : [p("ships")]), p("builder")],
      links: [
        { href: `#/world/${worldId}/map`, label: "Map and travel" },
        { href: `#/world/${worldId}/codex`, label: "Codex" },
        { href: `#/world/${worldId}/story`, label: "Chronicle" },
      ],
    },
  ];
  return hubs.filter((h) => h.panels.length || h.links?.length);
}

export function hubOf(hubs: Hub[], panel: Panel): HubId {
  return hubs.find((h) => h.panels.some((x) => x.id === panel))?.id ?? "adventure";
}

export function HubNav({
  hubs,
  panel,
  onPanel,
}: {
  hubs: Hub[];
  panel: Panel;
  onPanel: (p: Panel) => void;
}) {
  const current = hubOf(hubs, panel);
  const hub = hubs.find((h) => h.id === current);
  return (
    <nav className="hub-nav" aria-label="Hubs">
      <div className="hub-tabs" role="tablist">
        {hubs.map((h) => (
          <button
            key={h.id}
            role="tab"
            className={`hub-tab${h.panels.some((x) => x.attention) ? " attention" : ""}`}
            aria-selected={h.id === current}
            disabled={!!h.locked}
            title={h.locked ?? undefined}
            onClick={() => onPanel(h.panels[0]?.id ?? "story")}
          >
            {h.label}
            {h.locked ? " 🔒" : ""}
          </button>
        ))}
      </div>
      {hub && (hub.panels.length > 1 || hub.links?.length) ? (
        <div className="hub-panels">
          {hub.panels.map((x) => (
            <button
              key={x.id}
              className={`btn btn-small${x.attention ? " btn-attention" : ""}`}
              aria-pressed={x.id === panel}
              onClick={() => onPanel(x.id)}
            >
              {x.label}
            </button>
          ))}
          {hub.links?.map((l) => (
            <a key={l.href} className="btn btn-small" href={l.href}>
              {l.label}
            </a>
          ))}
        </div>
      ) : null}
    </nav>
  );
}
