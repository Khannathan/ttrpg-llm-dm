// The world map: SVG hexes with pan (drag/arrow keys), zoom (wheel/buttons/+ -),
// click-to-inspect, fog of war, region borders, coastlines, roads and places.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Hex, Journey, PartyHero, WorldMap } from "../api";
import { HEX_H, HEX_SIZE, HEX_W, hexCenter, hexCorners, hexPoints, key, mapPixelSize, neighborAcrossEdge } from "../hex";

export const TERRAIN_COLORS: Record<string, string> = {
  ocean: "#2f5866",
  shallows: "#4f8089",
  lake: "#45788a",
  river: "#5e8f96",
  plains: "#b3b57c",
  forest: "#62814f",
  jungle: "#3f6b45",
  hills: "#a8955f",
  mountains: "#8d857b",
  desert: "#d6bb7e",
  swamp: "#6c7657",
  tundra: "#c9d1cc",
  badlands: "#a8724f",
};

export const TERRAIN_NAMES: Record<string, string> = {
  ocean: "Open sea",
  shallows: "Coastal waters",
  lake: "Lake",
  river: "River",
  plains: "Plains",
  forest: "Forest",
  jungle: "Jungle",
  hills: "Hills",
  mountains: "Mountains",
  desert: "Desert",
  swamp: "Swamp",
  tundra: "Tundra",
  badlands: "Badlands",
};

const FOG = "#34413f";
const INK = "#2a2417";

interface View {
  x: number;
  y: number;
  k: number;
}

interface Props {
  map: WorldMap;
  showAll: boolean;
  selected: [number, number] | null;
  onSelect: (hex: Hex | null) => void;
  route?: [number, number][];
  /** Open the map centred here instead of on the party. */
  focus?: [number, number] | null;
  /** Other heroes out in the world (shown where you've explored). */
  others?: PartyHero[];
  /** Tint each region by the faction that rules it. */
  lands?: boolean;
}

/** Other players' heroes, grouped by tile, on tiles you've seen. */
function otherMarks(others: PartyHero[], revealed: [number, number][], showAll: boolean) {
  const seen = new Set(revealed.map(([c, r]) => key(c, r)));
  const byHex = new Map<string, { hex: [number, number]; names: string[]; online: boolean }>();
  for (const o of others) {
    if (!o.hex || !(showAll || seen.has(key(o.hex[0], o.hex[1])))) continue;
    const k = key(o.hex[0], o.hex[1]);
    const mark = byHex.get(k) ?? { hex: o.hex, names: [], online: false };
    mark.names.push(o.name);
    mark.online = mark.online || o.online;
    byHex.set(k, mark);
  }
  return [...byHex.values()];
}

/** A pennant on a pole: filled brass for quests under way, a pale outline for ones on offer. */
export function QuestFlag({ x, y, size, active }: { x: number; y: number; size: number; active: boolean }) {
  const h = size;
  return (
    <g className="quest-flag" pointerEvents="none">
      <line x1={x} y1={y} x2={x} y2={y - h} stroke="#ece6d6" strokeWidth={h * 0.2} strokeLinecap="round" opacity={0.85} />
      <line x1={x} y1={y} x2={x} y2={y - h} stroke="#2a2417" strokeWidth={h * 0.09} strokeLinecap="round" />
      <path
        d={`M${x},${y - h} L${x + h * 0.62},${y - h * 0.8} L${x},${y - h * 0.58} Z`}
        fill={active ? "#c9a646" : "#ece6d6"}
        stroke="#2a2417"
        strokeWidth={h * 0.07}
        strokeLinejoin="round"
      />
    </g>
  );
}

/** Two crossed blades: a grind spot. Brighter for a region's hardest. */
export function GrindMark({ x, y, size, hardest }: { x: number; y: number; size: number; hardest: boolean }) {
  const r = size / 2;
  return (
    <g className="grind-mark" pointerEvents="none">
      <circle cx={x} cy={y} r={r} fill={hardest ? "#7a2e24" : "#2a2417"} stroke="#ece6d6" strokeWidth={size * 0.08} />
      <path
        d={`M${x - r * 0.55},${y - r * 0.55} L${x + r * 0.55},${y + r * 0.55} M${x + r * 0.55},${y - r * 0.55} L${x - r * 0.55},${y + r * 0.55}`}
        stroke="#c9a646"
        strokeWidth={size * 0.12}
        strokeLinecap="round"
      />
    </g>
  );
}

/** A horned skull: a great foe's lair. Red-gold for a world boss, grey when the lair is empty. */
export function BossMark({ x, y, size, world, alive }: { x: number; y: number; size: number; world: boolean; alive: boolean }) {
  const r = size / 2;
  const ink = alive ? (world ? "#e0b84a" : "#ece6d6") : "#8a8478";
  return (
    <g className="boss-mark" pointerEvents="none" opacity={alive ? 1 : 0.6}>
      <path
        d={`M${x - r * 0.9},${y - r * 1.1} Q${x - r * 0.7},${y - r * 0.3} ${x - r * 0.4},${y - r * 0.4} M${x + r * 0.9},${y - r * 1.1} Q${x + r * 0.7},${y - r * 0.3} ${x + r * 0.4},${y - r * 0.4}`}
        stroke={ink}
        strokeWidth={size * 0.1}
        fill="none"
        strokeLinecap="round"
      />
      <circle cx={x} cy={y} r={r * 0.75} fill={world ? "#5a1414" : "#2a2417"} stroke={ink} strokeWidth={size * 0.08} />
      <circle cx={x - r * 0.28} cy={y - r * 0.05} r={r * 0.16} fill={ink} />
      <circle cx={x + r * 0.28} cy={y - r * 0.05} r={r * 0.16} fill={ink} />
      <path d={`M${x - r * 0.25},${y + r * 0.4} H${x + r * 0.25}`} stroke={ink} strokeWidth={size * 0.07} />
    </g>
  );
}

/** One flag per hex: filled if any quest there is under way. */
function questFlags(map: WorldMap): { hex: [number, number]; active: boolean }[] {
  const byHex = new Map<string, { hex: [number, number]; active: boolean }>();
  for (const q of map.quests ?? []) {
    const k = q.hex.join(",");
    const cur = byHex.get(k);
    byHex.set(k, { hex: q.hex, active: (cur?.active ?? false) || q.status === "active" });
  }
  return [...byHex.values()];
}

// Little pen strokes that give terrain texture, as one path per terrain.
function terrainMark(t: string, cx: number, cy: number): string {
  const s = HEX_SIZE;
  switch (t) {
    case "mountains":
      return `M${cx - s * 0.5},${cy + s * 0.3} L${cx - s * 0.1},${cy - s * 0.35} L${cx + s * 0.3},${cy + s * 0.3} M${cx},${cy + s * 0.3} L${cx + s * 0.25},${cy - s * 0.05} L${cx + s * 0.55},${cy + s * 0.3}`;
    case "hills":
      return `M${cx - s * 0.45},${cy + s * 0.15} q${s * 0.22},${-s * 0.35} ${s * 0.44},0 M${cx},${cy + s * 0.3} q${s * 0.22},${-s * 0.35} ${s * 0.44},0`;
    case "forest":
    case "jungle":
      return [-0.3, 0.15, -0.05]
        .map((dx, i) => {
          const x = cx + dx * s * 1.2;
          const y = cy + (i === 2 ? 0.25 : -0.05) * s;
          return `M${x},${y + s * 0.25} L${x},${y} M${x - s * 0.15},${y + s * 0.05} L${x},${y - s * 0.25} L${x + s * 0.15},${y + s * 0.05} Z`;
        })
        .join(" ");
    case "swamp":
      return `M${cx - s * 0.4},${cy} h${s * 0.25} M${cx - s * 0.05},${cy + s * 0.2} h${s * 0.3} M${cx},${cy - s * 0.2} v${s * 0.2} M${cx + s * 0.1},${cy - s * 0.25} v${s * 0.25}`;
    case "desert":
      return `M${cx - s * 0.45},${cy + s * 0.1} q${s * 0.2},${-s * 0.2} ${s * 0.4},0 t${s * 0.4},0`;
    case "badlands":
      return `M${cx - s * 0.4},${cy + s * 0.25} h${s * 0.2} v${-s * 0.3} h${s * 0.25} v${s * 0.3} h${s * 0.2}`;
    case "river":
    case "lake":
      return `M${cx - s * 0.45},${cy - s * 0.05} q${s * 0.15},${-s * 0.15} ${s * 0.3},0 t${s * 0.3},0 t${s * 0.3},0 M${cx - s * 0.3},${cy + s * 0.25} q${s * 0.15},${-s * 0.15} ${s * 0.3},0 t${s * 0.3},0`;
    case "tundra":
      return `M${cx - s * 0.3},${cy} h${s * 0.6} M${cx - s * 0.15},${cy + s * 0.2} h${s * 0.3}`;
    default:
      return "";
  }
}

function settlementGlyph(type: string, cx: number, cy: number) {
  const s = HEX_SIZE;
  switch (type) {
    case "city":
      return (
        <g>
          <circle cx={cx} cy={cy} r={s * 0.42} fill="#ece6d6" stroke={INK} strokeWidth={2} />
          <circle cx={cx} cy={cy} r={s * 0.2} fill={INK} />
        </g>
      );
    case "fortress":
      return <rect x={cx - s * 0.3} y={cy - s * 0.3} width={s * 0.6} height={s * 0.6} fill={INK} stroke="#ece6d6" strokeWidth={1.5} />;
    case "outpost":
      return <path d={`M${cx},${cy - s * 0.35} L${cx + s * 0.32},${cy + s * 0.25} L${cx - s * 0.32},${cy + s * 0.25} Z`} fill={INK} stroke="#ece6d6" strokeWidth={1.5} />;
    case "town":
      return <circle cx={cx} cy={cy} r={s * 0.3} fill={INK} stroke="#ece6d6" strokeWidth={2} />;
    default: // village, hamlet
      return <circle cx={cx} cy={cy} r={s * 0.2} fill={INK} stroke="#ece6d6" strokeWidth={1.5} />;
  }
}

function poiGlyph(cx: number, cy: number) {
  const s = HEX_SIZE * 0.28;
  return (
    <path
      d={`M${cx - s},${cy - s} L${cx + s},${cy + s} M${cx + s},${cy - s} L${cx - s},${cy + s}`}
      stroke="#7a1f2b"
      strokeWidth={3}
      strokeLinecap="round"
    />
  );
}

const MapLayers = memo(function MapLayers({
  map,
  showAll,
  detailed,
  lands,
}: {
  map: WorldMap;
  showAll: boolean;
  lands?: boolean;
  detailed: boolean;
}) {
  const layers = useMemo(() => {
    const grid = new Map<string, Hex>();
    for (const h of map.hexes) grid.set(key(h.col, h.row), h);
    const revealed = new Set(map.revealed.map(([c, r]) => key(c, r)));
    const seen = (c: number, r: number) => showAll || revealed.has(key(c, r));
    const isWater = (h?: Hex) => !h || h.terrain === "ocean" || h.terrain === "shallows" || h.terrain === "lake";

    const marks: Record<string, string[]> = {};
    let borders = "";
    let coast = "";
    const regionHexes = new Map<string, [number, number][]>();

    for (const h of map.hexes) {
      if (!seen(h.col, h.row)) continue;
      const [cx, cy] = hexCenter(h.col, h.row);
      const m = terrainMark(h.terrain, cx, cy);
      if (m) (marks[h.terrain] ??= []).push(m);
      if (isWater(h)) continue;
      if (h.region_id) {
        const list = regionHexes.get(h.region_id) ?? [];
        list.push([cx, cy]);
        regionHexes.set(h.region_id, list);
      }
      const corners = hexCorners(h.col, h.row);
      for (let e = 0; e < 6; e++) {
        const [nc, nr] = neighborAcrossEdge(h.col, h.row, e);
        const n = grid.get(key(nc, nr));
        const [a, b] = [corners[e], corners[(e + 1) % 6]];
        const seg = `M${a[0].toFixed(1)},${a[1].toFixed(1)}L${b[0].toFixed(1)},${b[1].toFixed(1)}`;
        if (isWater(n)) coast += seg;
        else if (e < 3 && n && n.region_id !== h.region_id && seen(nc, nr)) borders += seg;
      }
    }

    const labels = [...regionHexes.entries()].map(([id, pts]) => {
      const x = pts.reduce((s, p) => s + p[0], 0) / pts.length;
      const y = pts.reduce((s, p) => s + p[1], 0) / pts.length;
      const size = Math.min(34, 12 + Math.sqrt(pts.length) * 2.2);
      return { id, x, y, size, name: map.regions[id]?.name ?? "" };
    });

    const roads = map.roads
      .map((road) => {
        const pts = road.path.filter(([c, r]) => seen(c, r));
        if (pts.length < 2) return "";
        // Split where the road dips into fog so it doesn't jump across unknown land.
        let d = "";
        let prevSeen = false;
        for (const [c, r] of road.path) {
          const [x, y] = hexCenter(c, r);
          const ok = seen(c, r);
          d += ok ? `${prevSeen ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}` : "";
          prevSeen = ok;
        }
        return d;
      })
      .filter(Boolean);

    const features = Object.values(map.features).filter((f) => f.hex && seen(f.hex[0], f.hex[1]));
    return { grid, revealed, marks, borders, coast, labels, roads, features };
  }, [map, showAll]);

  return (
    <g>
      <defs>
        <pattern id="fog-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="8" stroke="#3e4c49" strokeWidth="2" />
        </pattern>
      </defs>
      {map.hexes.map((h) => {
        const visible = showAll || layers.revealed.has(key(h.col, h.row));
        return (
          <polygon
            key={key(h.col, h.row)}
            points={hexPoints(h.col, h.row, HEX_SIZE + 0.6)}
            fill={visible ? TERRAIN_COLORS[h.terrain] ?? "#777" : FOG}
          />
        );
      })}
      {lands &&
        map.hexes.map((h) => {
          const ruler = h.region_id ? map.lands?.[h.region_id] : null;
          if (!ruler || !(showAll || layers.revealed.has(key(h.col, h.row)))) return null;
          return (
            <polygon key={"l" + key(h.col, h.row)} points={hexPoints(h.col, h.row, HEX_SIZE + 0.6)} fill={ruler.colour} fillOpacity={0.32} />
          );
        })}
      {!showAll && (
        <path
          d={map.hexes
            .filter((h) => !layers.revealed.has(key(h.col, h.row)))
            .map((h) => "M" + hexPoints(h.col, h.row, HEX_SIZE + 0.6).replace(/ /g, " L") + "Z")
            .join("")}
          fill="url(#fog-hatch)"
        />
      )}
      {Object.entries(layers.marks).map(([t, ds]) => (
        <path
          key={t}
          d={ds.join(" ")}
          fill="none"
          stroke={t === "tundra" ? "#8a9792" : t === "river" || t === "lake" ? "rgba(220,235,235,0.45)" : "rgba(42,36,23,0.55)"}
          strokeWidth={1.3}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      ))}
      <path d={layers.coast} stroke="#1f3d44" strokeWidth={2.2} fill="none" strokeLinecap="round" />
      <path d={layers.borders} stroke="rgba(42,36,23,0.7)" strokeWidth={1.6} strokeDasharray="5 4" fill="none" />
      {layers.roads.map((d, i) => (
        <path key={i} d={d} stroke="#6b4a2b" strokeWidth={2.4} strokeDasharray="7 3" fill="none" strokeLinejoin="round" />
      ))}
      {layers.labels.map((l) => (
        <text key={l.id} className="region-label" x={l.x} y={l.y} fontSize={l.size} textAnchor="middle">
          {l.name}
        </text>
      ))}
      {layers.features.map((f) => {
        const [cx, cy] = hexCenter(f.hex![0], f.hex![1]);
        const showLabel = f.kind === "settlement" ? true : detailed;
        return (
          <g key={f.id}>
            {f.kind === "settlement" ? settlementGlyph(f.type, cx, cy) : poiGlyph(cx, cy)}
            {showLabel && (
              <text className="feature-label" x={cx} y={cy + HEX_SIZE * 0.95} fontSize={f.kind === "settlement" ? 13 : 11} textAnchor="middle">
                {f.name}
              </text>
            )}
          </g>
        );
      })}
    </g>
  );
});

export function HexMap({ map, showAll, selected, onSelect, route, focus, others, lands }: Props) {
  const frameRef = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 800, h: 600 });
  const [view, setView] = useState<View | null>(null);
  const [dragging, setDragging] = useState(false);
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const [mapW, mapH] = mapPixelSize(map.size.cols, map.size.rows);

  const fitK = Math.min(box.w / mapW, box.h / mapH);
  const minK = fitK * 0.8;
  const maxK = Math.max(fitK * 8, 3);

  const fit = useCallback(
    (focus?: [number, number]) => {
      if (focus) {
        const k = Math.max(fitK * 2.2, 1.1);
        const [fx, fy] = hexCenter(...focus);
        setView({ k, x: box.w / 2 - fx * k, y: box.h / 2 - fy * k });
      } else {
        setView({ k: fitK, x: (box.w - mapW * fitK) / 2, y: (box.h - mapH * fitK) / 2 });
      }
    },
    [box, fitK, mapW, mapH],
  );

  useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0) setBox({ w: width, h: height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // First view: zoom in on the party, so the map opens where the story starts.
  const initialised = useRef(false);
  useEffect(() => {
    if (initialised.current || box.w === 800) return;
    initialised.current = true;
    fit(focus ?? map.party?.hex);
  }, [box, fit, map.party, focus]);

  const v = view ?? { k: fitK, x: 0, y: 0 };

  const zoomAt = useCallback(
    (factor: number, sx: number, sy: number) => {
      setView((cur) => {
        const c = cur ?? v;
        const k = Math.min(maxK, Math.max(minK, c.k * factor));
        const f = k / c.k;
        return { k, x: sx - (sx - c.x) * f, y: sy - (sy - c.y) * f };
      });
    },
    [v, minK, maxK],
  );

  // Non-passive wheel listener so the page doesn't scroll while zooming.
  useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - rect.left, e.clientY - rect.top);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoomAt]);

  const hexAt = (sx: number, sy: number): Hex | null => {
    const mx = (sx - v.x) / v.k;
    const my = (sy - v.y) / v.k;
    const approxRow = Math.round((my - HEX_SIZE) / (HEX_H * 0.75));
    let best: Hex | null = null;
    let bestD = Infinity;
    for (let r = approxRow - 1; r <= approxRow + 1; r++) {
      const approxCol = Math.round((mx - HEX_W / 2) / HEX_W - 0.5 * (r & 1));
      for (let c = approxCol - 1; c <= approxCol + 1; c++) {
        const h = map.hexes[r * map.size.cols + c];
        if (!h || h.col !== c || h.row !== r) continue;
        const [cx, cy] = hexCenter(c, r);
        const d = (cx - mx) ** 2 + (cy - my) ** 2;
        if (d < bestD) {
          bestD = d;
          best = h;
        }
      }
    }
    return bestD <= HEX_SIZE * HEX_SIZE ? best : null;
  };

  const onPointerDown = (e: React.PointerEvent) => {
    (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, vx: v.x, vy: v.y, moved: false };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) > 4) {
      d.moved = true;
      setDragging(true);
    }
    if (d.moved) setView({ k: v.k, x: d.vx + dx, y: d.vy + dy });
  };
  const onPointerUp = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    setDragging(false);
    if (d && !d.moved) {
      const rect = frameRef.current!.getBoundingClientRect();
      onSelect(hexAt(e.clientX - rect.left, e.clientY - rect.top));
    }
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    const step = 60;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [step, 0],
      ArrowRight: [-step, 0],
      ArrowUp: [0, step],
      ArrowDown: [0, -step],
    };
    if (moves[e.key]) {
      e.preventDefault();
      setView({ ...v, x: v.x + moves[e.key][0], y: v.y + moves[e.key][1] });
    } else if (e.key === "+" || e.key === "=") zoomAt(1.25, box.w / 2, box.h / 2);
    else if (e.key === "-") zoomAt(0.8, box.w / 2, box.h / 2);
    else if (e.key === "Escape") onSelect(null);
  };

  const detailed = v.k > fitK * 1.8;

  return (
    <div className="map-frame" ref={frameRef}>
      <svg
        className={dragging ? "dragging" : undefined}
        tabIndex={0}
        role="application"
        aria-label="World map. Drag or use arrow keys to move, plus and minus to zoom, click a hex to inspect it."
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => {
          drag.current = null;
          setDragging(false);
        }}
        onKeyDown={onKeyDown}
      >
        <g transform={`translate(${v.x},${v.y}) scale(${v.k})`}>
          <MapLayers map={map} showAll={showAll} detailed={detailed} lands={lands} />
          {route && route.length > 1 && (
            <polyline
              className="route-line"
              points={route.map(([c, r]) => hexCenter(c, r).join(",")).join(" ")}
              fill="none"
              pointerEvents="none"
            />
          )}
          {questFlags(map).map(({ hex, active }) => {
            const [cx, cy] = hexCenter(...hex);
            return <QuestFlag key={hex.join(",")} x={cx + HEX_SIZE * 0.35} y={cy - HEX_SIZE * 0.05} size={HEX_SIZE * 1.15} active={active} />;
          })}
          {(map.grind ?? []).map((g) => {
            const [cx, cy] = hexCenter(...g.hex);
            return (
              <g key={g.id}>
                <title>{`${g.name}: grind spot, level ${g.level}, recommended card power ${g.recommended}`}</title>
                <GrindMark x={cx - HEX_SIZE * 0.3} y={cy - HEX_SIZE * 0.3} size={HEX_SIZE * 0.55} hardest={g.hardest} />
              </g>
            );
          })}
          {(map.bosses ?? []).map((b) => {
            const [cx, cy] = hexCenter(...b.hex);
            const what = b.world ? "world boss" : "region boss";
            return (
              <g key={b.id}>
                <title>{`${b.name}, ${b.title}: ${what}, level ${b.level}${b.alive ? "" : " (the lair stands empty for now)"}`}</title>
                <BossMark x={cx} y={cy + HEX_SIZE * 0.05} size={HEX_SIZE * (b.world ? 0.75 : 0.6)} world={b.world} alive={b.alive} />
              </g>
            );
          })}
          {(map.raids ?? []).map((r) => {
            const [cx, cy] = hexCenter(...r.hex);
            return (
              <g key={`raid-${r.town_id}`} className="raid-mark">
                <title>{`${r.by} will raid ${r.name} on day ${r.due}. Any hero there can stand against it.`}</title>
                <polygon points={hexPoints(r.hex[0], r.hex[1], HEX_SIZE - 3)} fill="none" stroke="#c0504d" strokeWidth={2.5} strokeDasharray="5 3" />
                <text x={cx + HEX_SIZE * 0.42} y={cy - HEX_SIZE * 0.42} textAnchor="middle" dominantBaseline="central" fontSize={HEX_SIZE * 0.5} fill="#e06a5f" fontWeight={700}>
                  !
                </text>
              </g>
            );
          })}
          {selected && (
            <polygon points={hexPoints(selected[0], selected[1], HEX_SIZE - 1.5)} fill="none" stroke="#c9a646" strokeWidth={3} />
          )}
          {otherMarks(others ?? [], map.revealed, showAll).map(({ hex, names, online }) => {
            const [cx, cy] = hexCenter(...hex);
            return (
              <g key={`o${hex.join(",")}`} className="other-heroes" pointerEvents="none">
                <title>{names.join(", ")}</title>
                <circle cx={cx - HEX_SIZE * 0.35} cy={cy + HEX_SIZE * 0.3} r={HEX_SIZE * 0.22} fill={online ? "#6fb59b" : "#4b5d57"} stroke="#ece6d6" strokeWidth={1.2} />
                {names.length > 1 && (
                  <text x={cx - HEX_SIZE * 0.35} y={cy + HEX_SIZE * 0.3} textAnchor="middle" dominantBaseline="central" fontSize={HEX_SIZE * 0.28} fill="#22302e" fontWeight={700}>
                    {names.length}
                  </text>
                )}
              </g>
            );
          })}
          {map.journey && <JourneyMark journey={map.journey} />}
          {map.party && (
            <g pointerEvents="none">
              <circle className="party-ring" cx={hexCenter(...map.party.hex)[0]} cy={hexCenter(...map.party.hex)[1]} r={HEX_SIZE * 0.9} />
              <circle cx={hexCenter(...map.party.hex)[0]} cy={hexCenter(...map.party.hex)[1]} r={HEX_SIZE * 0.9} fill="none" stroke="#c9a646" strokeWidth={2} />
            </g>
          )}
        </g>
      </svg>
      <div className="map-controls">
        <button className="btn" onClick={() => zoomAt(1.3, box.w / 2, box.h / 2)} aria-label="Zoom in">+</button>
        <button className="btn" onClick={() => zoomAt(1 / 1.3, box.w / 2, box.h / 2)} aria-label="Zoom out">−</button>
        <button className="btn" onClick={() => fit()} aria-label="Show whole map" title="Show whole map">⤢</button>
        {map.party && (
          <button className="btn" onClick={() => fit(map.party!.hex)} aria-label="Center on party" title="Center on party">◎</button>
        )}
      </div>
    </div>
  );
}


/** The party on the road: a token that moves along the journey's path in real time. */
function JourneyMark({ journey }: { journey: Journey }) {
  const [start] = useState(() => Date.now());
  const [now, setNow] = useState(start);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(t);
  }, []);
  const total = journey.left / Math.max(0.001, 1 - journey.progress);
  const done = journey.progress >= 1 ? 1 : Math.min(1, journey.progress + (now - start) / 1000 / Math.max(0.1, total));
  const steps = journey.path.length - 1;
  const at = done * steps;
  const i = Math.min(steps, Math.floor(at));
  const [ax, ay] = hexCenter(...journey.path[i]);
  const [bx, by] = hexCenter(...journey.path[Math.min(steps, i + 1)]);
  const f = at - i;
  const x = ax + (bx - ax) * f;
  const y = ay + (by - ay) * f;
  const line = journey.path.map((h) => hexCenter(...h).join(",")).join(" ");
  return (
    <g pointerEvents="none" className="journey-mark">
      <title>On the road</title>
      <polyline points={line} fill="none" stroke="#c9a646" strokeWidth={2} strokeDasharray="4 4" opacity={0.8} />
      <circle cx={x} cy={y} r={HEX_SIZE * 0.45} fill="#c9a646" stroke="#22302e" strokeWidth={2} />
    </g>
  );
}
