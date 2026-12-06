import { useEffect, useMemo, useState } from "react";
import { api, type Entity, type Hex, type LoreEntry, type WorldDetail, type WorldMap } from "../api";
import { Chronicle, useJob } from "../components/Chronicle";
import { HexMap, TERRAIN_NAMES } from "../components/HexMap";
import { key } from "../hex";
import { Markdown, Paragraphs } from "../md";

type Tab = "map" | "story" | "codex";

export function WorldView({ worldId, tab }: { worldId: string; tab: Tab }) {
  const [world, setWorld] = useState<WorldDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const load = () =>
    api
      .world(worldId)
      .then((w) => {
        setWorld(w);
        setJobId(w.job_id ?? null);
      })
      .catch((e) => setError(e.message));

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);

  const { job } = useJob(jobId, () => load());

  if (error) {
    return (
      <div className="page">
        <div className="measure">
          <div className="error">{error}</div>
          <a href="#/">Back to your worlds</a>
        </div>
      </div>
    );
  }
  if (!world) return <div className="page muted">Opening the world…</div>;

  if (world.status !== "ready") {
    const resume = async () => {
      try {
        const { job_id } = await api.resumeWorld(worldId);
        setJobId(job_id);
      } catch (e) {
        setError((e as Error).message);
      }
    };
    const running = job && (job.status === "running" || job.status === "pending");
    return (
      <div className="page">
        <div className="measure chronicle">
          <h1>{running ? "Creating your world" : "This world isn't finished"}</h1>
          {job && <Chronicle job={job} />}
          {!running && (
            <>
              {(job?.error || world.error) && <div className="error">{job?.error || world.error}</div>}
              <p className="muted">Finished steps are saved. Resuming picks up where creation stopped.</p>
              <button className="btn btn-primary" onClick={resume}>
                Resume creation
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="topbar" style={{ paddingTop: 0 }}>
        <span className="world-title">{world.overview?.name}</span>
        <nav aria-label="World">
          {(
            [
              ["map", "Map"],
              ["story", "Story"],
              ["codex", "Codex"],
            ] as [Tab, string][]
          ).map(([t, label]) => (
            <a key={t} className="tab" href={`#/world/${worldId}/${t}`} aria-current={tab === t ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </div>
      {tab === "map" && <MapTab worldId={worldId} />}
      {tab === "story" && <StoryTab world={world} />}
      {tab === "codex" && <CodexTab worldId={worldId} />}
    </>
  );
}

// ---- map ---------------------------------------------------------------------

function MapTab({ worldId }: { worldId: string }) {
  const [map, setMap] = useState<WorldMap | null>(null);
  const [lore, setLore] = useState<LoreEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Hex | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    api.map(worldId).then(setMap).catch((e) => setError(e.message));
    api.lore(worldId).then(setLore).catch(() => {});
  }, [worldId]);

  if (error) return <div className="page error">{error}</div>;
  if (!map) return <div className="page muted">Unrolling the map…</div>;

  return (
    <div className="map-layout">
      <div className="map-pane">
        <HexMap map={map} showAll={showAll} selected={selected ? [selected.col, selected.row] : null} onSelect={setSelected} />
        <label className="map-toggle">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          Reveal the whole map (spoilers)
        </label>
      </div>
      <aside className="sidebar" aria-live="polite">
        <HexDetails worldId={worldId} map={map} hex={selected} showAll={showAll} lore={lore} />
      </aside>
    </div>
  );
}

function HexDetails({
  worldId,
  map,
  hex,
  showAll,
  lore,
}: {
  worldId: string;
  map: WorldMap;
  hex: Hex | null;
  showAll: boolean;
  lore: LoreEntry[];
}) {
  const [entity, setEntity] = useState<Entity | null>(null);
  const revealed = useMemo(() => new Set(map.revealed.map(([c, r]) => key(c, r))), [map]);
  const visible = hex ? showAll || revealed.has(key(hex.col, hex.row)) : false;

  useEffect(() => {
    setEntity(null);
    if (hex?.feature_id && visible) api.entity(worldId, hex.feature_id).then(setEntity).catch(() => {});
  }, [worldId, hex, visible]);

  if (!hex) {
    return (
      <>
        <h2>The map</h2>
        <p className="muted">Click any hex to see what's there. Drag to move around, scroll to zoom.</p>
        <p className="muted">
          The ring marks your party's starting town. Shaded hexes are lands you haven't explored yet; they open up as you travel once
          play begins.
        </p>
        <MapKey />
      </>
    );
  }
  if (!visible) {
    return (
      <>
        <h2>Unexplored</h2>
        <p className="muted">You haven't travelled here yet.</p>
      </>
    );
  }
  const region = hex.region_id ? map.regions[hex.region_id] : null;
  const regionLore = region ? lore.find((l) => l.entity_id === region.id) : null;
  const featureLore = hex.feature_id ? lore.find((l) => l.entity_id === hex.feature_id) : null;
  const isParty = map.party && map.party.hex[0] === hex.col && map.party.hex[1] === hex.row;
  const d = entity?.data as Record<string, unknown> | undefined;

  return (
    <>
      {entity ? (
        <>
          <div className="kind">{String(d?.kind ?? entity.kind).replace(/_/g, " ")}</div>
          <h2>{entity.name}</h2>
          {isParty && <p className="status-note">Your party is here.</p>}
          {featureLore ? <Markdown text={featureLore.body} /> : <p>{String(d?.description ?? "")}</p>}
        </>
      ) : (
        <h2>{TERRAIN_NAMES[hex.terrain] ?? hex.terrain}</h2>
      )}
      <dl className="facts">
        <dt>Terrain</dt>
        <dd>{TERRAIN_NAMES[hex.terrain] ?? hex.terrain}</dd>
        {region && (
          <>
            <dt>Region</dt>
            <dd>{region.name}</dd>
          </>
        )}
        {hex.road && (
          <>
            <dt>Road</dt>
            <dd>Yes</dd>
          </>
        )}
        <dt>Hex</dt>
        <dd>
          {hex.col}, {hex.row}
        </dd>
      </dl>
      {!entity && regionLore && (
        <>
          <h3>{region!.name}</h3>
          <Markdown text={regionLore.body.split("\n\n")[0]} />
        </>
      )}
    </>
  );
}

function MapKey() {
  const rows: [string, React.ReactNode][] = [
    ["City", <circle cx="10" cy="10" r="7" fill="#ece6d6" stroke="#2a2417" strokeWidth="2" />],
    ["Town", <circle cx="10" cy="10" r="5" fill="#2a2417" stroke="#ece6d6" strokeWidth="2" />],
    ["Village", <circle cx="10" cy="10" r="3.5" fill="#2a2417" stroke="#ece6d6" strokeWidth="1.5" />],
    ["Fortress", <rect x="5" y="5" width="10" height="10" fill="#2a2417" stroke="#ece6d6" strokeWidth="1.5" />],
    ["Ruin, dungeon or lair", <path d="M5,5 L15,15 M15,5 L5,15" stroke="#7a1f2b" strokeWidth="3" strokeLinecap="round" />],
    ["Road", <path d="M2,10 H18" stroke="#6b4a2b" strokeWidth="2.4" strokeDasharray="5 2" />],
    ["Region border", <path d="M2,10 H18" stroke="#2a2417" strokeWidth="1.6" strokeDasharray="4 3" />],
  ];
  return (
    <dl className="facts" aria-label="Map key">
      {rows.map(([label, glyph]) => (
        <div key={label} style={{ display: "contents" }}>
          <dt>
            <svg width="20" height="20" aria-hidden="true" style={{ background: "#b3b57c", borderRadius: 2 }}>
              {glyph}
            </svg>
          </dt>
          <dd>{label}</dd>
        </div>
      ))}
    </dl>
  );
}

// ---- story ---------------------------------------------------------------------

function StoryTab({ world }: { world: WorldDetail }) {
  const ov = world.overview!;
  const op = world.opening;
  return (
    <div className="page">
      <article className="measure">
        <h1>{ov.name}</h1>
        <p className="lede">{ov.tagline}</p>
        <Paragraphs text={ov.premise} />

        {op && (
          <section className="section">
            <h2>{op.title}</h2>
            <div className="narration">
              <Paragraphs text={op.narration} />
            </div>
            {op.hooks.length > 0 && (
              <>
                <h3>Leads to follow</h3>
                {op.hooks.map((h) => (
                  <p key={h.title}>
                    <strong>{h.title}.</strong> {h.summary}
                  </p>
                ))}
              </>
            )}
          </section>
        )}

        <section className="section">
          <h2>History</h2>
          <ol className="history">
            {ov.history.map((era) => (
              <li key={era.name}>
                <strong>{era.name}</strong>
                {era.summary}
              </li>
            ))}
          </ol>
          <p className="muted">{ov.calendar_note}</p>
        </section>
      </article>
    </div>
  );
}

// ---- codex ---------------------------------------------------------------------

const CATEGORY_NAMES: Record<string, string> = {
  world: "The world",
  history: "History",
  legend: "Legends",
  deity: "Gods",
  race: "Peoples",
  class: "Classes",
  region: "Regions",
  faction: "Factions",
  settlement: "Settlements",
  location: "Places",
  npc: "People",
  rumor: "Rumors",
  player: "Your notes",
};
const CATEGORY_ORDER = Object.keys(CATEGORY_NAMES);

function CodexTab({ worldId }: { worldId: string }) {
  const [entries, setEntries] = useState<LoreEntry[] | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    api.lore(worldId).then((es) => {
      setEntries(es);
      setCurrent(es.find((e) => e.category === "world")?.id ?? es[0]?.id ?? null);
    });
  }, [worldId]);

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const map = new Map<string, LoreEntry[]>();
    for (const e of entries ?? []) {
      if (q && !e.title.toLowerCase().includes(q) && !e.body.toLowerCase().includes(q)) continue;
      const list = map.get(e.category) ?? [];
      list.push(e);
      map.set(e.category, list);
    }
    return [...map.entries()].sort((a, b) => {
      const ia = CATEGORY_ORDER.indexOf(a[0]);
      const ib = CATEGORY_ORDER.indexOf(b[0]);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
  }, [entries, query]);

  if (!entries) return <div className="page muted">Opening the codex…</div>;
  const entry = entries.find((e) => e.id === current);

  return (
    <div className="page">
      <div className="wide codex">
        <nav className="codex-index" aria-label="Codex entries">
          <input className="codex-search" type="search" placeholder="Search the codex" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search the codex" />
          {groups.length === 0 && <p className="muted">Nothing matches.</p>}
          {groups.map(([cat, list]) => (
            <div key={cat}>
              <h3>{CATEGORY_NAMES[cat] ?? cat}</h3>
              <ul>
                {list.map((e) => (
                  <li key={e.id}>
                    <button onClick={() => setCurrent(e.id)} aria-current={e.id === current ? "true" : undefined}>
                      {e.title}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        {entry && (
          <article className="entry">
            <div className="kind status-note">{CATEGORY_NAMES[entry.category] ?? entry.category}</div>
            <h2>{entry.title}</h2>
            <Markdown text={entry.body} />
          </article>
        )}
      </div>
    </div>
  );
}
