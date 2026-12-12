import { describe, expect, it } from "vitest";
import type { PlayState } from "./api";
import { hubOf, hubsFor } from "./components/Hubs";

const state = (level: number, extra: Record<string, unknown> = {}) =>
  ({
    character: { level, xp: 0, inventory: [], location: { settlement_id: null, hex: null } },
    play: { mode: "story", turn: 1 },
    companions: [],
    quests: [],
    addons: [],
    combat: null,
    ...extra,
  }) as unknown as PlayState;

describe("hubsFor", () => {
  it("opens hubs as the hero grows", () => {
    const fresh = hubsFor(state(1), "w", true);
    const open = (hs: typeof fresh) => hs.filter((h) => !h.locked).map((h) => h.id);
    expect(open(fresh)).toEqual(["adventure", "hero", "world"]);
    expect(fresh.find((h) => h.id === "holdings")).toBeUndefined(); // no add-ons, no holdings
    const grown = hubsFor(state(12, { addons: ["building"] }), "w", true);
    expect(open(grown)).toEqual(["adventure", "hero", "fights", "skills", "town", "holdings", "world"]);
  });
  it("finds the hub of a screen", () => {
    const hs = hubsFor(state(5), "w", true);
    expect(hubOf(hs, "deck")).toBe("hero");
    expect(hubOf(hs, "grind")).toBe("fights");
    expect(hubOf(hs, "renown")).toBe("town");
    expect(hubOf(hs, "ships")).toBe("world");
    expect(hubOf(hs, "builder")).toBe("world");
  });
});
