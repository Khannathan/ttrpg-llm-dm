import { useEffect, useRef, useState } from "react";
import { api, type PlayState } from "../api";
import { distance, open, path, type Point } from "./paths";

const town = [
  ["forge", "Smithy", 151, 174],
  ["ask", "Lantern Inn", 272, 507],
  ["mine", "Silver vein", 747, 438],
  ["hunt", "Churchyard", 866, 193],
  ["enter", "Silent Abbey", 500, 183],
] as const;
const crypt = [
  ["crypt", "Drowned crypt", 225, 225],
  ["boss", "Ninth Bell", 500, 225],
  ["shrine", "Sun shrine", 776, 225],
  ["extract", "Exit", 500, 468],
] as const;

// Hand-pixelled armour, surcoat and boots. The cloak, feet and plume move separately.
function knight(g: CanvasRenderingContext2D, x: number, y: number, step: number, face: number, ally = false) {
  g.save();
  g.translate(Math.round(x), Math.round(y));
  g.scale(face, 1);
  const r = (c: string, l: number, t: number, w: number, h: number) => {
    g.fillStyle = c;
    g.fillRect(l, t, w, h);
  };
  const k = "#161229",
    a = ally ? "#295492" : "#a22439",
    b = ally ? "#72e0e3" : "#ff6451",
    s = "#a8b0c3",
    w = "#fff4cf",
    gold = "#f9bc52";
  r("#15102299", -13, -2, 26, 5);
  r(k, -10, -30, 21, 23);
  for (const i of [-1, 1]) {
    const f = step * i;
    r(k, i * 5 - 4, -10 + f, 8, 10);
    r("#66576b", i * 5 - 2, -10 + f, 4, 6);
    r(s, i * 5 - 2, -8 + f, 5, 2);
  }
  g.translate(0, -Math.abs(step) / 2);
  r(k, -12, -28, 23, 13);
  r(a, -12 - Math.abs(step), -21, 10, 15);
  r(b, -12 - Math.abs(step), -18, 2, 9);
  r("#596385", -7, -27, 15, 13);
  r(s, -4, -27, 9, 10);
  r(gold, -7, -16, 15, 3);
  r(k, -10, -40, 19, 15);
  r(k, -7, -43, 13, 4);
  r(s, -8, -38, 16, 11);
  r(w, -5, -41, 11, 4);
  r("#3b405f", -8, -36, 4, 9);
  r(k, -2, -35, 11, 5);
  r(gold, 1, -34, 2, 2);
  r(gold, 6, -34, 2, 2);
  r(w, 3, -39, 2, 12);
  r(a, -10, -46, 13, 5);
  r(b, -8, -47, 10, 2);
  r(a, -13 - step, -44, 6, 7);
  r("#ffba45", -7, -26, 15, 3);
  r(w, 1, -26, 3, 3);
  r(k, -14, -25, 11, 11);
  r(s, -13, -24, 9, 7);
  r(w, -11, -24, 6, 2);
  r(k, -13, -17, 10, 11);
  r(a, -12, -16, 8, 9);
  r(gold, -9, -15, 2, 6);
  r(gold, -11, -13, 6, 2);
  r(s, 9, -22, 4, 7);
  r(w, 10, -22, 3, 3);
  g.restore();
}
export function Walk({
  abbey,
  stage,
  select,
  paused,
  allies,
  world,
  players,
}: {
  world: string;
  players: PlayState["players"];
  abbey: boolean;
  stage?: string;
  select: (a: string) => void;
  paused: boolean;
  allies: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [near, setNear] = useState("");
  const pos = useRef<Point>(abbey ? [500, 406] : [484, 414]);
  const peers = useRef<Record<string, Point>>({});
  const roster = useRef(players);
  roster.current = players;
  const grouped = !!players?.length;
  useEffect(() => {
    peers.current = {};
    if (!grouped) return;
    let stopped = false,
      timer = 0;
    async function exchange() {
      const [x, y] = pos.current;
      try {
        const result = await api.vesperPosition(world, Math.round(x), Math.round(y), abbey);
        if (!stopped) peers.current = result;
      } catch {
        peers.current = {};
      }
      if (!stopped) timer = window.setTimeout(exchange, 300);
    }
    exchange();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [world, abbey, grouped]);
  const route = useRef<Point[]>([]);
  const goal = useRef("");
  const places = abbey ? crypt : town;
  const active = (k: string) => !abbey || k === "extract" || (k === "boss" ? stage === "altar" : stage === "fork");
  const pick = useRef(select);
  pick.current = select;
  function move(p: Point, id = "") {
    route.current = path(pos.current, p, abbey);
    goal.current = id;
  }
  useEffect(() => {
    const keys = new Set<string>();
    if (paused) {
      goal.current = "";
      route.current = [];
      setNear("");
    }
    let closeBy = "";
    const down = (e: KeyboardEvent) => {
      if (paused || e.altKey || e.ctrlKey || e.metaKey) return;
      const k = e.key.toLowerCase();
      if (k === "e" && !e.repeat && closeBy) {
        pick.current(closeBy);
        return;
      }
      if (["w", "s", "a", "d", "arrowleft", "arrowright", "arrowup", "arrowdown"].includes(k)) {
        e.preventDefault();
        keys.add(k);
        route.current = [];
        goal.current = "";
      }
    };
    const up = (e: KeyboardEvent) => keys.delete(e.key.toLowerCase());
    const blur = () => keys.clear();
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    const g = canvas.current!.getContext("2d")!;
    let frame = 0,
      prev = performance.now(),
      face = 1,
      phase = 0;
    const drawn = new Map<string, Point>();
    function tick(time: number) {
      const dt = Math.min(0.04, (time - prev) / 1000);
      prev = time;
      const p = pos.current;
      let moved = false;
      if (!paused) {
        const held = (a: string, b: string) => Number(keys.has(a) || keys.has(b));
        let dx = held("d", "arrowright") - held("a", "arrowleft");
        let dy = held("s", "arrowdown") - held("w", "arrowup");
        let budget = dt * 190;
        if (dx || dy) {
          budget /= Math.hypot(dx, dy);
          if (open(p[0] + dx * budget, p[1] + dy * budget, abbey)) {
            p[0] += dx * budget;
            p[1] += dy * budget;
            moved = true;
          } else if (dx && open(p[0] + dx * budget, p[1], abbey)) {
            p[0] += dx * budget;
            moved = true;
          } else if (dy && open(p[0], p[1] + dy * budget, abbey)) {
            p[1] += dy * budget;
            moved = true;
          }
        }
        while (route.current.length && budget > 0) {
          const q = route.current[0],
            d = distance(p, q);
          dx = q[0] - p[0];
          dy = q[1] - p[1];
          moved = true;
          if (d <= budget) {
            p[0] = q[0];
            p[1] = q[1];
            route.current.shift();
            budget -= d;
          } else {
            p[0] += (dx * budget) / d;
            p[1] += (dy * budget) / d;
            budget = 0;
          }
        }
        if (dx) face = Math.sign(dx);
        const close = places.find(([, , x, y]) => distance(p, [x, y]) < 35)?.[0] ?? "";
        if (close !== closeBy) {
          closeBy = close;
          setNear(close);
        }
        if (goal.current && route.current.length === 0) {
          if (close === goal.current) pick.current(close);
          goal.current = "";
        }
      }
      g.clearRect(0, 0, 1000, 563);
      for (let j = 0; j < 44; j++) {
        g.fillStyle = "rgba(255,207,110," + (0.36 + 0.34 * Math.sin(time / 650 + j)) + ")";
        g.fillRect(
          (j * 131 + Math.sin(time / 2000 + j) * 8) % 1000,
          (j * 73 + 560 - ((time / 60) % 560)) % 560,
          2,
          2,
        );
      }
      for (let j = 2; j < route.current.length; j += 4) {
        const [x, y] = route.current[j];
        g.fillStyle = "#ffe9a5";
        g.fillRect(x - 1, y - 1, 3, 3);
      }
      if (moved) phase += dt * 16;
      for (let i = allies; i > 0; i--)
        knight(
          g,
          p[0] - face * i * 21,
          p[1] + (i % 2 ? 9 : -9),
          moved ? Math.round(Math.sin(phase + i) * 2) : 0,
          face,
          true,
        );
      for (const peer of roster.current ?? []) {
        const target = peers.current[peer.id];
        if (!target) continue;
        const last = drawn.get(peer.id) ?? ([...target] as Point);
        const facing = target[0] < last[0] ? -1 : 1;
        const walking = distance(last, target) > 3;
        last[0] += (target[0] - last[0]) * Math.min(1, dt * 10);
        last[1] += (target[1] - last[1]) * Math.min(1, dt * 10);
        drawn.set(peer.id, last);
        const left = last[0] + (distance(last, p) < 20 ? 24 : 0);
        knight(g, left, last[1], walking ? Math.round(Math.sin(time / 70) * 2) : 0, facing, true);
        g.font = "bold 13px sans-serif";
        g.textAlign = "center";
        g.lineWidth = 3;
        g.strokeStyle = "#101024";
        g.strokeText(peer.name, left, last[1] - 52);
        g.fillStyle = "#a7f9ff";
        g.fillText(peer.name, left, last[1] - 52);
      }
      knight(g, ...p, moved ? Math.round(Math.sin(phase) * 2) : 0, face);
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
    };
  }, [abbey, allies, paused, places]);
  return (
    <div
      className="vf-field"
      style={{ backgroundImage: "url(/assets/" + (abbey ? "abbey" : "vesperfall") + ".webp)" }}
    >
      <canvas
        width="1000"
        height="563"
        ref={canvas}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          move([((e.clientX - rect.left) * 1000) / rect.width, ((e.clientY - rect.top) * 563) / rect.height]);
        }}
      />
      {places.map(([id, name, x, y]) => (
        <button
          key={id}
          disabled={!active(id) || paused}
          aria-label={name}
          className={"vf-marker" + (near === id ? " close" : "")}
          style={{ left: x / 10 + "%", top: y / 5.63 + "%" }}
          onClick={() => move([x, y], id)}
        >
          {near === id ? "E · " : ""}
          {name}
        </button>
      ))}
    </div>
  );
}
