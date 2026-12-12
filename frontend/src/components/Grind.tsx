// Grind spots: places where the same foes keep coming back (see app/play/grind.py). Chain
// card fights there with no DM; every fifth in a row is the spot's boss, and beating it
// fills the well, a short rest that doesn't count against the day's two.
import { useEffect, useState } from "react";
import { api, type Delve, type AwayRun, type GrindSpot, type GrindView, type Lair, type PlayState, type SpotDrops } from "../api";

type Run = (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;

/** How the party's card power compares with what a spot asks for. */
export function cpVerdict(cp: number | null, spot: { recommended: number; offline: number }): { word: string; cls: string } {
  if (cp == null) return { word: "", cls: "" };
  if (cp >= spot.offline) return { word: "strong enough to grind it unattended", cls: "cp-easy" };
  if (cp >= spot.recommended) return { word: "ready", cls: "cp-ready" };
  if (cp >= spot.recommended * 0.85) return { word: "a stretch", cls: "cp-stretch" };
  return { word: "too weak for now", cls: "cp-hard" };
}

function SpotFacts({ spot, cp }: { spot: GrindSpot; cp: number | null }) {
  const verdict = cpVerdict(cp, spot);
  return (
    <>
      <p className="grind-meta">
        {spot.band ? `Levels ${spot.band[0]}-${spot.band[1]}` : `Level ${spot.level}`} · {spot.region} · recommended card power <strong>{spot.recommended}</strong> · offline{" "}
        <strong>{spot.offline}</strong>
        {spot.hardest && <span className="grind-hardest"> · the region's hardest spot</span>}
      </p>
      {verdict.word && (
        <p className={`grind-verdict ${verdict.cls}`}>
          Your party's card power is {cp}: {verdict.word}.
        </p>
      )}
    </>
  );
}

export function GrindPanel({
  worldId,
  busy,
  inFight,
  onRun,
  onClose,
}: {
  worldId: string;
  busy: string | null;
  inFight: boolean;
  onRun: Run;
  onClose: () => void;
}) {
  const [view, setView] = useState<GrindView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .grind(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);

  const fight = async () => {
    if (await onRun("To the fight…", () => api.grindFight(worldId))) onClose();
  };
  const reload = () => api.grind(worldId).then(setView).catch(() => undefined);
  const leave = async () => {
    await onRun("Setting the party to grind…", () => api.awayStart(worldId));
    reload();
  };
  const callBack = async () => {
    await onRun("Calling the party back…", () => api.awayStop(worldId));
    reload();
  };
  const well = async () => {
    await onRun("Drinking from the well…", () => api.grindWell(worldId));
    api.grind(worldId).then(setView).catch(() => undefined);
  };

  const challenge = async () => {
    if (await onRun("Into the lair…", () => api.bossFight(worldId))) onClose();
  };

  const here = view?.here ?? null;
  const run = view?.run ?? null;
  const others = (view?.spots ?? []).filter((s) => s.id !== here?.id);
  return (
    <div className="gear-view grind-view">
      <header className="gear-head">
        <div>
          <h2>Grind spots</h2>
          <p className="muted">
            In every region the same foes keep gathering in a few places. Fight them as often as you like: no DM, just the
            cards. Every {view?.boss_every ?? 5}th fight in a row brings the spot's boss, and beating it fills the spot's
            well, a short rest that doesn't use one of the day's two.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Looking around…</p>}
      {view && here && (
        <section className="grind-here">
          <h3>{here.name}</h3>
          <p>{here.description}</p>
          <SpotFacts spot={here} cp={view.party_cp} />
          <p className="grind-foes">
            Here you'll meet {here.foes.map((f) => f.name).join(" and ")}
            {here.boss ? `, and now and then ${here.boss.name}` : ""}.
          </p>
          {run && (
            <p className="grind-run">
              {run.streak ? `${run.streak} won in a row. ` : "No run yet. "}
              {run.next_boss ? "The next fight is the boss." : `The boss comes in ${run.to_boss} fights.`}
              {run.well ? " The well is full." : ""}
            </p>
          )}
          <div className="begin-row">
            <button className="btn btn-primary" disabled={!!busy || inFight} onClick={fight}>
              {run?.next_boss ? "Face the boss" : run?.streak ? "Next fight" : "Start fighting"}
            </button>
            <button
              className="btn"
              disabled={!!busy || inFight}
              title="A short chain of scenes (checks, choices, fights) ending at this place's heart"
              onClick={async () => {
                if (await onRun("Setting out…", () => api.delve(worldId, "start"))) onClose();
              }}
            >
              Delve into it
            </button>
            {run?.well && (
              <button className="btn" disabled={!!busy || inFight} onClick={well}>
                Drink from the well
              </button>
            )}
          </div>
          {here.drops && <DropTable drops={here.drops} />}
          <AwaySection view={view} here={here} busy={busy} inFight={inFight} onLeave={leave} onCallBack={callBack} />
        </section>
      )}
      {view?.lair && <LairSection lair={view.lair} cp={view.party_cp} busy={busy} inFight={inFight} onFight={challenge} />}
      {view && !here && !view.lair && <p className="muted">There's no grind spot on this tile. Travel to one you've seen on the map.</p>}
      {view && others.length > 0 && (
        <section>
          <h3>Spots you've seen</h3>
          <ul className="grind-list">
            {others.map((s) => (
              <li key={s.id}>
                <strong>{s.name}</strong> <span className="muted">({s.region})</span>
                <SpotFacts spot={s} cp={view.party_cp} />
                <a href={`#/world/${worldId}/map/${s.hex[0]},${s.hex[1]}`}>Show on map</a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

const RARITY_ORDER = ["common", "uncommon", "rare", "epic", "legendary"];

/** Each foe's drop chances, and what an hour there is worth on average. */
function DropTable({ drops }: { drops: SpotDrops }) {
  const pct = (n: number) => (n >= 1 ? `${n.toFixed(n % 1 ? 1 : 0)}%` : `${n}%`);
  return (
    <details className="drop-table">
      <summary>Drops and an hour's worth</summary>
      <table>
        <thead>
          <tr>
            <th>Foe</th>
            <th>Gear or scroll</th>
            {RARITY_ORDER.map((r) => (
              <th key={r} className={`rarity-${r}`}>
                {r}
              </th>
            ))}
            <th>Pouch</th>
            <th>Gold</th>
            <th>XP</th>
          </tr>
        </thead>
        <tbody>
          {drops.foes.map((f) => (
            <tr key={f.name}>
              <td>
                {f.name} <span className="muted">({f.threat})</span>
              </td>
              <td>{pct(f.drop)}</td>
              {RARITY_ORDER.map((r) => (
                <td key={r}>{f.rarity[r] ? pct(f.rarity[r]) : "-"}</td>
              ))}
              <td>{pct(f.pouch)}</td>
              <td>{f.gold}</td>
              <td>{f.xp}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        About a fifth of gear drops are scrolls instead. An hour of active grinding ({drops.fights_per_hour} fights) is worth about{" "}
        <strong>{Math.round(drops.per_hour.xp).toLocaleString()} XP</strong>,{" "}
        <strong>{Math.round(drops.per_hour.gold).toLocaleString()} gold</strong>, {drops.per_hour.items} pieces of gear and{" "}
        {drops.per_hour.scrolls} scrolls.
        {drops.unique ? ` The region's hardest spot: a ${drops.unique}% chance of a unique each fight.` : ""}
        {drops.shards ? ` Great relic shards: ${drops.shards.chance}% a fight, about ${drops.shards.per_hour} an hour.` : ""}
      </p>
    </details>
  );
}

/** The great foe whose lair the party stands in: a big fight, no DM, a trophy for everyone. */
function LairSection({
  lair,
  cp,
  busy,
  inFight,
  onFight,
}: {
  lair: Lair;
  cp: number | null;
  busy: string | null;
  inFight: boolean;
  onFight: () => void;
}) {
  const verdict = cpVerdict(cp, { recommended: lair.recommended, offline: Infinity });
  const back = lair.back_at ? Math.max(1, Math.round((lair.back_at * 1000 - Date.now()) / 3_600_000)) : 0;
  return (
    <section className={`grind-here lair${lair.world ? " lair-world" : ""}`}>
      <h3>
        {lair.name}, <span className="lair-title">{lair.title}</span>
      </h3>
      <p className="muted">{lair.world ? "A world boss" : `The great foe of ${lair.region}`}</p>
      <p>{lair.description}</p>
      <p className="grind-meta">
        Level {lair.level} · recommended card power <strong>{lair.recommended}</strong> per hero ·{" "}
        {lair.world ? "six" : "three"} times a boss's HP · every hero takes a trophy of {lair.world ? "epic" : "rare"} quality
        or better
      </p>
      {verdict.word && (
        <p className={`grind-verdict ${verdict.cls}`}>
          Your party's card power is {cp}: {verdict.word}.
        </p>
      )}
      {lair.alive ? (
        <div className="begin-row">
          <button className="btn btn-primary" disabled={!!busy || inFight} onClick={onFight}>
            Challenge {lair.name}
          </button>
        </div>
      ) : (
        <p className="muted">The lair stands empty. In about {back} hours something new will claim it.</p>
      )}
    </section>
  );
}

/** Under the story while a run is on: the next fight and the well, one click away. */
/** A story delve under way: its steps, and what to do next. */
export function DelveBar({ worldId, delve, busy, onRun }: { worldId: string; delve: Delve; busy: string | null; onRun: Run }) {
  const step = delve.current;
  const mark: Record<string, string> = { passed: "✓", won: "✓", chose: "✓", failed: "✗", lost: "✗", open: "●", ahead: "○" };
  return (
    <div className="grind-bar delve-bar" role="group" aria-label="Delve">
      <span>
        <strong>Delve: {delve.name}</strong>{" "}
        <span className="muted" aria-label="Steps">
          {delve.steps.map((s) => mark[s.state] ?? "○").join(" ")}
        </span>
      </span>
      {step?.kind === "choice" &&
        step.options?.map((o, i) => (
          <button key={o} className={`btn${i === 0 ? " btn-primary" : ""}`} disabled={!!busy} title={i === 0 ? "Bolder: a harder next fight, a bigger purse" : "Safer"} onClick={() => onRun("Choosing…", () => api.delve(worldId, "choose", i))}>
            {o}
          </button>
        ))}
      {step && step.kind !== "choice" && (
        <button className="btn btn-primary" disabled={!!busy} onClick={() => onRun("Onward…", () => api.delve(worldId, "next"))}>
          {step.kind === "check" ? `Face it (${step.skill}, DC ${step.dc})` : step.boss ? "Face the heart of it" : "Fight on"}
        </button>
      )}
      <button className="btn" disabled={!!busy} title="Leave with half of what you've earned so far" onClick={() => onRun("Leaving…", () => api.delve(worldId, "leave"))}>
        Leave
      </button>
    </div>
  );
}

export function GrindBar({
  worldId,
  grind,
  busy,
  onRun,
  onOpen,
}: {
  worldId: string;
  grind: { name: string; streak: number; well: boolean };
  busy: string | null;
  onRun: Run;
  onOpen: () => void;
}) {
  return (
    <div className="grind-bar" role="group" aria-label="Grind spot">
      <span>
        <strong>{grind.name || "Grind spot"}</strong>
        {grind.streak ? ` · ${grind.streak} won in a row` : ""}
        {grind.well ? " · the well is full" : ""}
      </span>
      <button className="btn btn-primary" disabled={!!busy} onClick={() => onRun("To the fight…", () => api.grindFight(worldId))}>
        Next fight
      </button>
      {grind.well && (
        <button className="btn" disabled={!!busy} onClick={() => onRun("Drinking from the well…", () => api.grindWell(worldId))}>
          Drink from the well
        </button>
      )}
      <button className="btn" onClick={onOpen}>
        Spot details
      </button>
    </div>
  );
}

function AwaySection({
  view,
  here,
  busy,
  inFight,
  onLeave,
  onCallBack,
}: {
  view: GrindView;
  here: GrindSpot;
  busy: string | null;
  inFight: boolean;
  onLeave: () => void;
  onCallBack: () => void;
}) {
  const run = view.away?.status === "active" ? view.away : null;
  const strong = view.party_cp != null && view.party_cp >= here.offline;
  return (
    <div className="grind-away">
      <h4>While you're away</h4>
      {run ? (
        <>
          <p>
            {run.began
              ? `The party is fighting at ${run.name}: ${run.fights} fights so far.`
              : `Once every player has gone, the party fights here by itself for up to ${view.away_hours} hours.`}
          </p>
          <button className="btn" disabled={!!busy} onClick={onCallBack}>
            Call them back
          </button>
        </>
      ) : (
        <>
          <p className="muted small">
            One fight every 4 minutes, for up to {view.away_hours} hours, only while the host's PC is on. The game plays your
            hand, uses no potions, finds half as much, drinks from the well when it fills, and stops before anyone drops
            below a quarter of their HP. Needs card power {here.offline}.
          </p>
          <button className="btn" disabled={!!busy || inFight || !strong} onClick={onLeave}>
            Grind here while I'm away
          </button>
          {!strong && <span className="muted small"> Your party isn't strong enough to be left here yet.</span>}
        </>
      )}
    </div>
  );
}

/** What the party did while its players were away: shown until the player has read it. */
export function AwayReport({ run, busy, onSeen }: { run: AwayRun; busy: string | null; onSeen: () => void }) {
  return (
    <section className="away-report" aria-label="While you were away">
      <h3>While you were away</h3>
      {run.fights ? (
        <p>
          The party fought {run.fights} time{run.fights === 1 ? "" : "s"} at {run.name} and won {run.won}
          {run.bosses ? `, ${run.bosses} of them against the boss` : ""}: <strong>{run.xp} XP</strong> and{" "}
          <strong>{run.gold} gold</strong> each{run.wells ? `, and drank from the well ${run.wells} time${run.wells === 1 ? "" : "s"}` : ""}.
        </p>
      ) : (
        <p>The party never got started at {run.name}.</p>
      )}
      {run.items.length > 0 && (
        <ul className="away-items">
          {run.items.map((i, n) => (
            <li key={n} className={`rarity-${i.rarity}`}>
              {i.name} <span className="muted small">({i.rarity}, {i.hero})</span>
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">{run.reason}</p>
      <button className="btn btn-primary" disabled={!!busy} onClick={onSeen}>
        Got it
      </button>
    </section>
  );
}
