// Local coordinates are independent of the generated world's hex coordinates.
export type Point = [number, number];
type Road = [number, number, number, number, number];
const roads: Road[] = [
  [18, 278, 978, 278, 17],
  [120, 280, 124, 182, 16],
  [124, 182, 235, 150, 16],
  [128, 170, 80, 151, 13],
  [500, 278, 500, 167, 20],
  [500, 278, 487, 399, 30],
  [487, 399, 486, 528, 26],
  [486, 528, 251, 514, 15],
  [487, 525, 723, 525, 16],
  [720, 526, 752, 423, 14],
  [752, 423, 843, 378, 15],
  [843, 378, 905, 277, 18],
  [905, 277, 862, 180, 15],
  [862, 180, 874, 105, 10],
  [162, 277, 206, 375, 13],
  [206, 375, 311, 382, 14],
  [311, 382, 480, 416, 19],
  [247, 515, 284, 493, 14],
  [725, 523, 809, 538, 13],
];
function inside(x: number, y: number, [a, b, c, d, r]: Road) {
  const u = c - a,
    v = d - b;
  const t = Math.max(0, Math.min(1, ((x - a) * u + (y - b) * v) / (u * u + v * v)));
  return (x - a - u * t) ** 2 + (y - b - v * t) ** 2 <= r * r;
}
export function open(x: number, y: number, abbey: boolean) {
  if (abbey)
    return (x >= 125 && x <= 875 && y >= 210 && y <= 455) || (x >= 440 && x <= 560 && y >= 450 && y < 525);
  return roads.some((r) => inside(x, y, r));
}
export function distance(a: Point, b: Point) {
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}
// Flood the walkable grid and snap off-road clicks to the nearest reachable cell.
export function path(from: Point, to: Point, abbey: boolean): Point[] {
  const id = (x: number, y: number) => Math.round(y / 6) * 200 + Math.round(x / 6);
  const pos = (i: number): Point => [(i % 200) * 6, Math.floor(i / 200) * 6];
  const start = id(...from),
    end = id(...to),
    queue = [start],
    prev = new Map([[start, -1]]);
  let best = start;
  for (let i = 0; i < queue.length; i++) {
    const u = queue[i];
    if (distance(pos(u), to) < distance(pos(best), to)) best = u;
    if (u === end) break;
    for (const step of [1, -1, 200, -200, 199, -199, 201, -201]) {
      const v = u + step;
      if (!prev.has(v) && open(...pos(v), abbey)) {
        prev.set(v, u);
        queue.push(v);
      }
    }
  }
  const out: Point[] = [];
  for (let u = best; u !== start; u = prev.get(u)!) out.push(pos(u));
  return out.reverse();
}
