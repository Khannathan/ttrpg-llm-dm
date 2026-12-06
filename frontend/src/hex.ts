// Hex geometry matching the backend: pointy-top hexes, "odd-r" offset coordinates
// (odd rows are shifted half a hex to the right).

export const HEX_SIZE = 20; // center-to-corner radius in map units
export const HEX_W = Math.sqrt(3) * HEX_SIZE;
export const HEX_H = 2 * HEX_SIZE;

export function hexCenter(col: number, row: number): [number, number] {
  const x = HEX_W * (col + 0.5 * (row & 1)) + HEX_W / 2;
  const y = HEX_H * 0.75 * row + HEX_SIZE;
  return [x, y];
}

export function hexCorners(col: number, row: number, size = HEX_SIZE): [number, number][] {
  const [cx, cy] = hexCenter(col, row);
  const pts: [number, number][] = [];
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 180) * (60 * i - 30);
    pts.push([cx + size * Math.cos(a), cy + size * Math.sin(a)]);
  }
  return pts;
}

export function hexPoints(col: number, row: number, size = HEX_SIZE): string {
  return hexCorners(col, row, size)
    .map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`)
    .join(" ");
}

export function mapPixelSize(cols: number, rows: number): [number, number] {
  return [HEX_W * (cols + 0.5), HEX_H * 0.75 * (rows - 1) + HEX_H];
}

function toCube(col: number, row: number): [number, number, number] {
  const q = col - (row - (row & 1)) / 2;
  return [q, row, -q - row];
}

export function hexDistance(a: [number, number], b: [number, number]): number {
  const [ax, ay, az] = toCube(...a);
  const [bx, by, bz] = toCube(...b);
  return Math.max(Math.abs(ax - bx), Math.abs(ay - by), Math.abs(az - bz));
}

export function neighbors(col: number, row: number): [number, number][] {
  const d =
    row % 2 === 0
      ? [[1, 0], [-1, 0], [0, -1], [-1, -1], [0, 1], [-1, 1]]
      : [[1, 0], [-1, 0], [1, -1], [0, -1], [1, 1], [0, 1]];
  return d.map(([dc, dr]) => [col + dc, row + dr]);
}

// Edge i of hexCorners runs from corner i to corner i+1. This maps each edge to the
// neighbour across it, so region borders can be drawn edge by edge.
export function neighborAcrossEdge(col: number, row: number, edge: number): [number, number] {
  const odd = row & 1;
  const deltas: [number, number][] = [
    [1, 0], // edge 0: right
    [odd ? 1 : 0, 1], // edge 1: lower-right
    [odd ? 0 : -1, 1], // edge 2: lower-left
    [-1, 0], // edge 3: left
    [odd ? 0 : -1, -1], // edge 4: upper-left
    [odd ? 1 : 0, -1], // edge 5: upper-right
  ];
  const [dc, dr] = deltas[edge];
  return [col + dc, row + dr];
}

export const key = (c: number, r: number) => `${c},${r}`;
