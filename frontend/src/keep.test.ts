import { describe, expect, it } from "vitest";
import type { RebuildPart } from "./api";
import { blocked, keepAll, remakeAll, settled } from "./components/KeepParts";

const part = (key: string, extra: Partial<RebuildPart> = {}): RebuildPart => ({
  key,
  step: key,
  label: key[0].toUpperCase() + key.slice(1),
  needs: [],
  pickable: false,
  entries: null,
  ...extra,
});

const parts = [
  part("regions", { pickable: true, entries: [{ name: "Ashen Vale", line: "" }, { name: "Saltmarsh", line: "" }] }),
  part("settlements", { pickable: true, entries: [{ name: "Brindle", line: "" }] }),
  part("grind", { needs: ["regions", "settlements"] }),
  part("your_lore", { step: "", pickable: true, entries: [{ name: "My song", line: "" }] }),
];

describe("rebuild choices", () => {
  it("starts with everything kept and every entry ticked", () => {
    const c = keepAll(parts);
    expect(c.regions).toEqual({ mode: "keep", keep: [0, 1], instructions: "" });
    expect(blocked(parts[2], parts, c)).toBeNull();
  });

  it("can't keep a part whose needs are made again or picked", () => {
    const c = { ...keepAll(parts), regions: { mode: "pick" as const, keep: [0], instructions: "" } };
    expect(blocked(parts[2], parts, c)).toContain("Regions");
    expect(settled(parts, c).grind.mode).toBe("remake");
  });

  it("making everything again leaves the player's own things as they were", () => {
    const c = remakeAll(parts, keepAll(parts));
    expect(c.regions.mode).toBe("remake");
    expect(c.your_lore.mode).toBe("keep");
  });
});
