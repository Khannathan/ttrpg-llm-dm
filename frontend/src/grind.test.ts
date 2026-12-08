import { describe, expect, it } from "vitest";
import { cpVerdict } from "./components/Grind";

describe("cpVerdict", () => {
  const spot = { recommended: 100, offline: 150 };
  it("compares the party's card power with the spot's", () => {
    expect(cpVerdict(160, spot).cls).toBe("cp-easy");
    expect(cpVerdict(100, spot).cls).toBe("cp-ready");
    expect(cpVerdict(90, spot).cls).toBe("cp-stretch");
    expect(cpVerdict(60, spot).cls).toBe("cp-hard");
    expect(cpVerdict(null, spot).word).toBe("");
  });
});
