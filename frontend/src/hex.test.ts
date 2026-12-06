import { describe, expect, it } from "vitest";
import { hexCenter, hexCorners, hexDistance, neighborAcrossEdge, neighbors } from "./hex";

describe("hex geometry", () => {
  it("puts each edge's neighbour on the far side of that edge", () => {
    for (const [c, r] of [[3, 4], [3, 5], [0, 0], [7, 2]] as [number, number][]) {
      const [cx, cy] = hexCenter(c, r);
      const corners = hexCorners(c, r);
      for (let e = 0; e < 6; e++) {
        const [a, b] = [corners[e], corners[(e + 1) % 6]];
        const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        const expected = [2 * mid[0] - cx, 2 * mid[1] - cy];
        const [nc, nr] = neighborAcrossEdge(c, r, e);
        const [nx, ny] = hexCenter(nc, nr);
        expect(nx).toBeCloseTo(expected[0], 5);
        expect(ny).toBeCloseTo(expected[1], 5);
      }
    }
  });

  it("matches the backend's neighbour and distance rules", () => {
    expect(neighbors(2, 2).every((n) => hexDistance([2, 2], n) === 1)).toBe(true);
    expect(neighbors(2, 3).every((n) => hexDistance([2, 3], n) === 1)).toBe(true);
    expect(hexDistance([0, 0], [3, 0])).toBe(3);
    expect(hexDistance([0, 0], [0, 4])).toBe(4);
    expect(hexDistance([0, 0], [2, 4])).toBe(4);
  });
});
