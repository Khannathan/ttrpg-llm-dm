// Grind spots: places where the same foes keep coming back (see app/play/grind.py). Chain
// card fights there with no DM; every fifth in a row is the spot's boss, and beating it
// fills the well, a short rest that doesn't count against the day's two.
import { useEffect, useState } from "react";
import { api, type GrindSpot, type GrindView, type PlayState } from "../api";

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
        Level {spot.level} · {spot.region} · recommended card power <strong>{spot.recommended}</strong> · offline{" "}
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
  const well = async () => {
    await onRun("Drinking from the well…", () => api.grindWell(worldId));
    api.grind(worldId).then(setView).catch(() => undefined);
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
      {view && !view.cards && (
        <p className="notice">Grind spots use card fights. The host can switch this world's Fights setting to Cards.</p>
      )}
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
            <button className="btn btn-primary" disabled={!!busy || inFight || !view.cards} onClick={fight}>
              {run?.next_boss ? "Face the boss" : run?.streak ? "Next fight" : "Start fighting"}
            </button>
            {run?.well && (
              <button className="btn" disabled={!!busy || inFight} onClick={well}>
                Drink from the well
              </button>
            )}
          </div>
        </section>
      )}
      {view && !here && <p className="muted">There's no grind spot on this tile. Travel to one you've seen on the map.</p>}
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

/** Under the story while a run is on: the next fight and the well, one click away. */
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
