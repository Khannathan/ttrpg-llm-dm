import { useEffect, useMemo, useState } from "react";
import { api, type Continent, type Entity, type Hex, type LoreEntry, type PartyHero, type PlayState, type RoutePreview, type Spot, type WorldDetail, type WorldMap } from "../api";
import { Chronicle, useJob } from "../components/Chronicle";
import { Characters } from "../components/Characters";
import { Codex } from "../components/Codex";
import { Editor } from "../components/Editor";
import { HexMap, QuestFlag, GrindMark, BossMark, TERRAIN_NAMES } from "../components/HexMap";
import { Play } from "../components/Play";
import { Players } from "../components/Players";
import { WorldReview } from "../components/WorldReview";
import { WorldCensus } from "../components/Census";
import { useIsHost } from "../account";
import { go } from "../router";
import { key } from "../hex";
import { Markdown, Paragraphs } from "../md";

type Tab = "play" | "map" | "story" | "codex" | "characters" | "edit" | "players";

export function WorldView({ worldId, tab, sub }: { worldId: string; tab: Tab; sub?: string }) {
  const [world, setWorld] = useState<WorldDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const isHost = useIsHost();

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

  if (world.status === "review" && !(job && (job.status === "running" || job.status === "pending"))) {
    return <WorldReview worldId={worldId} onFinished={load} />;
  }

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
              ["play", "Play"],
              ["map", "Map"],
              ["story", "Story"],
              ["codex", "Codex"],
              ["characters", "Characters"],
              ["edit", "Edit"],
              ["players", "Players"],
            ] as [Tab, string][]
          )
            .filter(([t]) => isHost || (t !== "edit" && t !== "players"))
            .map(([t, label]) => (
            <a key={t} className="tab" href={`#/world/${worldId}/${t}`} aria-current={tab === t ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </div>
      {tab === "play" && <Play worldId={worldId} />}
      {tab === "map" && <MapTab key={sub ?? "map"} worldId={worldId} sub={sub} continents={world.continents ?? []} />}
      {tab === "story" && <StoryTab world={world} />}
      {tab === "codex" && <Codex worldId={worldId} />}
      {tab === "characters" && <Characters key={sub ?? "list"} worldId={worldId} sub={sub} />}
      {tab === "edit" && <Editor worldId={worldId} sub={sub} />}
      {tab === "players" && <Players worldId={worldId} />}
    </>
  );
}

// ---- map ---------------------------------------------------------------------

function Growing({ continents }: { continents: Continent[] }) {
  if (continents.length < 2) return null;
  const ready = continents.filter((c) => c.status === "ready");
  const building = continents.find((c) => c.status === "building");
  return (
    <div className="panel growing">
      <strong>
        {ready.length} of {continents.length} continents charted
      </strong>
      {ready.length > 1 && <p className="muted small">Known across the sea: {ready.slice(1).map((c) => c.name).join(", ")}. Only a ship could reach them.</p>}
      {ready.length < continents.length && (
        <p className="muted small">
          {building ? "The world model is shaping another land while it isn't busy" : "More lands wait to be shaped"}. You'll hear of each one in the
          codex when it's ready.
        </p>
      )}
    </div>
  );
}

function MapTab({ worldId, sub, continents = [] }: { worldId: string; sub?: string; continents?: Continent[] }) {
  // #/world/<id>/map/<col>,<row> opens the map on that hex (quest log links use it).
  const focus = useMemo<[number, number] | null>(() => {
    const m = /^(\d+),(\d+)$/.exec(sub ?? "");
    return m ? [Number(m[1]), Number(m[2])] : null;
  }, [sub]);
  const [map, setMap] = useState<WorldMap | null>(null);
  const [lore, setLore] = useState<LoreEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Hex | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [lands, setLands] = useState(false);
  const [play, setPlay] = useState<PlayState | null>(null);
  const [route, setRoute] = useState<RoutePreview | null>(null);
  const [others, setOthers] = useState<PartyHero[]>([]);

  useEffect(() => {
    api
      .map(worldId)
      .then((m) => {
        setMap(m);
        if (focus) setSelected(m.hexes.find((h) => h.col === focus[0] && h.row === focus[1]) ?? null);
      })
      .catch((e) => setError(e.message));
    api.lore(worldId).then(setLore).catch(() => {});
    api.play(worldId).then(setPlay).catch(() => {});
    api.others(worldId).then(setOthers).catch(() => {});
  }, [worldId]);

  if (error) return <div className="page error">{error}</div>;
  if (!map) return <div className="page muted">Unrolling the map…</div>;

  return (
    <div className="map-layout">
      <div className="map-pane">
        <HexMap
          map={map}
          showAll={showAll}
          selected={selected ? [selected.col, selected.row] : null}
          onSelect={setSelected}
          route={route?.path}
          focus={focus}
          others={others.filter((o) => !play?.adventure || (o.party ?? o.id) !== play.adventure)}
          lands={lands}
        />
        <div className="map-toggles">
        <label className="map-toggle">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          Reveal the whole map (spoilers)
        </label>
        <label className="map-toggle">
          <input type="checkbox" checked={lands} onChange={(e) => setLands(e.target.checked)} />
          Show who rules each region
        </label>
        </div>
      </div>
      <aside className="sidebar" aria-live="polite">
        <Growing continents={continents} />
        <WorldCensus worldId={worldId} />
        <HexDetails worldId={worldId} map={map} hex={selected} showAll={showAll} lore={lore} />
        {play?.active && selected && (
          <TravelBox worldId={worldId} map={map} play={play} hex={selected} onRoute={setRoute} />
        )}
      </aside>
    </div>
  );
}

function TravelBox({
  worldId,
  map,
  play,
  hex,
  onRoute,
}: {
  worldId: string;
  map: WorldMap;
  play: PlayState;
  hex: Hex;
  onRoute: (r: RoutePreview | null) => void;
}) {
  const [preview, setPreview] = useState<RoutePreview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [going, setGoing] = useState(false);
  const here = map.party?.hex;
  const isHere = here && here[0] === hex.col && here[1] === hex.row;

  useEffect(() => {
    setPreview(null);
    setProblem(null);
    onRoute(null);
    if (isHere) return;
    let live = true;
    api
      .route(worldId, [hex.col, hex.row])
      .then((r) => {
        if (!live) return;
        setPreview(r);
        onRoute(r);
      })
      .catch((e) => live && setProblem(e.message));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, hex.col, hex.row, isHere]);

  if (isHere) return null;
  const inFight = play.play?.mode === "combat" || !!play.journey;
  const travel = async () => {
    setGoing(true);
    setProblem(null);
    try {
      await api.travel(worldId, [hex.col, hex.row]);
      go(`/world/${worldId}/play`);
    } catch (e) {
      setProblem((e as Error).message);
      setGoing(false);
    }
  };
  return (
    <div className="travel-box">
      <h3>Travel</h3>
      {problem && <p className="muted">{problem}</p>}
      {preview && (
        <>
          <p>
            {preview.days} {preview.days === 1 ? "day" : "days"} on foot to {preview.destination ?? "this spot"}
            {preview.secs ? ` (about ${preview.secs < 90 ? `${preview.secs} seconds` : `${Math.round(preview.secs / 60)} minutes`} of real time)` : ""}.
            {preview.regions.length > 0 && (
              <span className="muted"> Through {preview.regions.map((r) => map.regions[r]?.name ?? r).join(", ")}.</span>
            )}
          </p>
          <p className="muted small">Roads are quicker and safer. Wild, dangerous regions can bring trouble on the way.</p>
          <button className="btn btn-primary" onClick={travel} disabled={going || inFight}>
            {going ? "On the road…" : "Travel here"}
          </button>
          {inFight && <p className="muted small">{play.journey ? "You're already on the road." : "Finish the fight first."}</p>}
        </>
      )}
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
  const [spots, setSpots] = useState<Spot[]>([]);
  useEffect(() => {
    setSpots([]);
    if (hex && visible) api.spots(worldId, hex.col, hex.row).then(setSpots).catch(() => {});
  }, [worldId, hex, visible]);

  if (!hex) {
    return (
      <>
        <h2>The map</h2>
        <p className="muted">Click any hex to see what's there. Drag to move around, scroll to zoom.</p>
        <p className="muted">
          The ring marks your party, flags mark your quests and crossed blades mark grind spots and horned skulls mark the lairs of great foes. Shaded hexes are lands you haven't explored yet; they open up as you travel. Once your
          adventure has begun, click a hex to travel there.
        </p>
        <MapKey />
      </>
    );
  }
  const questsHere = (map.quests ?? []).filter((q) => q.hex[0] === hex.col && q.hex[1] === hex.row);
  const questNote = questsHere.length > 0 && (
    <div className="quest-here">
      <h3>Quests here</h3>
      <ul>
        {questsHere.map((q) => (
          <li key={q.quest_id}>
            <strong>{q.title}</strong>{" "}
            <span className="muted small">
              {q.status === "active" ? "under way" : "on offer"} · {q.place}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
  if (!visible) {
    return (
      <>
        <h2>Unexplored</h2>
        <p className="muted">You haven't travelled here yet.</p>
        {questNote}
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
      {questNote}
      <dl className="facts">
        <dt>Terrain</dt>
        <dd>{TERRAIN_NAMES[hex.terrain] ?? hex.terrain}</dd>
        {region && (
          <>
            <dt>Region</dt>
            <dd>{region.name}</dd>
          </>
        )}
        {region && map.lands?.[region.id] && (
          <>
            <dt>Ruled by</dt>
            <dd>
              {map.lands[region.id]!.name}
              <span className="muted small">
                {" "}
                ({Math.round(map.lands[region.id]!.tax * 100)}% tax
                {map.lands[region.id]!.patrols < 0 ? ", patrolled roads" : map.lands[region.id]!.patrols > 0 ? ", lawless roads" : ""}; they
                see you as {map.lands[region.id]!.welcome})
              </span>
            </dd>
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
      {spots.length > 0 && (
        <div className="spots-here">
          <h3>To train here</h3>
          <ul>
            {spots.map((s) => (
              <li key={s.skill}>
                <strong>{s.name}</strong>{" "}
                <span className="muted small">
                  up to {s.best} (level {s.need})
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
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
    ["Quest under way", <QuestFlag x={7} y={17} size={14} active />],
    ["Quest on offer", <QuestFlag x={7} y={17} size={14} active={false} />],
    ["Grind spot", <GrindMark x={10} y={10} size={15} hardest={false} />],
    ["A region's hardest grind spot", <GrindMark x={10} y={10} size={15} hardest />],
    ["A region boss's lair", <BossMark x={10} y={11} size={13} world={false} alive />],
    ["A world boss's lair", <BossMark x={10} y={11} size={13} world alive />],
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
