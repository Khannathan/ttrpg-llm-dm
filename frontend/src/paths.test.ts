import { expect, it } from "vitest";
import { distance, open, path, type Point } from "./components/paths";

it("routes from spawn to every encounter and back over bridges", () => {
  const town: Point[] = [
    [151, 174],
    [272, 507],
    [747, 438],
    [866, 193],
    [500, 183],
  ];
  const abbey: Point[] = [
    [225, 225],
    [500, 225],
    [776, 225],
    [500, 468],
  ];
  for (const dungeon of [false, true]) {
    let here: Point = dungeon ? [500, 406] : [484, 414];
    for (const dest of dungeon ? abbey : town) {
      const route = path(here, dest, dungeon);
      for (const point of route) expect(open(...point, dungeon)).toBe(true);
      here = route.at(-1)!;
      expect(distance(here, dest)).toBeLessThan(6);
    }
  }
  expect(open(680, 396, false)).toBe(false);
});
