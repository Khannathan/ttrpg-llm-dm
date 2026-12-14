// The World builder panel: what the models are working on for this world right now.
// World creation or a redone step, continents still being shaped across the sea, pictures
// waiting to be drawn, and every model request running or waiting in line.
import { useEffect, useState } from "react";
import { api, type BuilderState, type ModelRequest } from "../api";

const POLL_MS = 2000;

function secs(s: number): string {
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60);
  if (m >= 60) return `${Math.floor(m / 60)} h ${m % 60} min`;
  return `${m} min ${Math.round(s - m * 60)} s`;
}

function modelName(r: ModelRequest, twoMachines: boolean): string {
  if (r.role === "dm") return "DM model";
  return twoMachines ? "World model (its own machine)" : "World model";
}

/** One line for the headline: what's happening, or that nothing is. */
export function builderHeadline(b: BuilderState): string {
  const now = b.running[0];
  if (now) return b.running.length > 1 ? `${now.what}, and ${b.running.length - 1} more` : now.what;
  if (b.waiting.length) return `${b.waiting.length} waiting for the model`;
  const building = b.continents.find((c) => c.status === "building");
  if (building) return `Resting between pieces of ${building.name || "a new continent"}`;
  return "Nothing is being built right now";
}

function RequestRow({ r, twoMachines, now }: { r: ModelRequest; twoMachines: boolean; now: number }) {
  const ran = r.started_at ? (r.ended_at ?? now) - r.started_at : 0;
  const waited = (r.started_at ?? r.ended_at ?? now) - r.queued_at;
  return (
    <li className={`builder-req ${r.status}`}>
      <span className="builder-what">{r.what}</span>
      <span className="muted small">
        {modelName(r, twoMachines)}
        {r.background ? " · background, lets play go first" : ""}
        {r.status === "running" && ` · ${secs(Math.max(0, ran))} so far`}
        {r.status === "waiting" && ` · waiting ${secs(Math.max(0, waited))}`}
        {(r.status === "done" || r.status === "failed") && ` · took ${secs(Math.max(0, ran))}`}
        {r.status === "failed" && " · failed"}
      </span>
    </li>
  );
}

export function BuilderPanel({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const [b, setB] = useState<BuilderState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now() / 1000);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .builder(worldId)
        .then((x) => {
          if (!alive) return;
          setB(x);
          setError(null);
          setNow(Date.now() / 1000);
        })
        .catch((e) => alive && setError(e.message));
    load();
    const poll = window.setInterval(load, POLL_MS);
    const clock = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => {
      alive = false;
      window.clearInterval(poll);
      window.clearInterval(clock);
    };
  }, [worldId]);

  const job = b?.job;
  const building = b?.continents.filter((c) => c.status !== "ready") ?? [];
  return (
    <div className="gear-view builder-view">
      <header className="gear-head">
        <div>
          <h2>World builder</h2>
          <p className="muted" aria-live="polite">
            {b ? builderHeadline(b) : "Asking the world builder…"}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {b && (
        <>
          {b.model === "stand-in" && <p className="muted small">The stand-in model is on (Settings), so its answers are placeholders, not a real model.</p>}

          <h3>Working on now</h3>
          {b.running.length ? (
            <ul className="builder-list">
              {b.running.map((r) => (
                <RequestRow key={r.id} r={r} twoMachines={b.two_machines} now={now} />
              ))}
            </ul>
          ) : (
            <p className="muted">The model isn't working on anything for this world.</p>
          )}

          {b.waiting.length > 0 && (
            <>
              <h3>Waiting in line ({b.waiting.length})</h3>
              <p className="muted small">Your story and fights always go first; background work waits its turn.</p>
              <ol className="builder-list">
                {b.waiting.map((r) => (
                  <RequestRow key={r.id} r={r} twoMachines={b.two_machines} now={now} />
                ))}
              </ol>
            </>
          )}
          {b.elsewhere > 0 && (
            <p className="muted small">
              {b.elsewhere} more {b.elsewhere === 1 ? "request" : "requests"} for another world share the same model.
            </p>
          )}

          {job && (
            <>
              <h3>{job.kind === "review" ? "Redoing a step" : "Building the world"}</h3>
              <ol className="builder-steps">
                {job.steps.map((s) => (
                  <li key={s.key} className={s.status}>
                    {s.status === "done" ? "✓ " : s.status === "running" ? "… " : ""}
                    {s.label}
                    {s.message && <span className="muted small"> · {s.message}</span>}
                  </li>
                ))}
              </ol>
            </>
          )}

          {b.continents.length > 0 && (
            <>
              <h3>
                Continents ({b.continents.length - building.length} of {b.continents.length} charted)
              </h3>
              {building.length > 0 && (
                <p className="muted small">
                  New lands are shaped one piece at a time,{" "}
                  {b.two_machines ? "whenever the world model is free" : "only after the model has been quiet for a little while"}, so
                  play never waits on them.
                </p>
              )}
              <ul className="builder-list">
                {b.continents.map((c) => (
                  <li key={c.index} className={`builder-continent ${c.status}`}>
                    <span className="builder-what">
                      {c.name || `Continent ${c.index + 1}`}
                      {c.index === 0 ? " (where you began)" : ""}
                    </span>
                    {c.status === "ready" ? (
                      <span className="muted small">Charted</span>
                    ) : (
                      <>
                        <span className="muted small">
                          {c.status === "building" ? `Step ${Math.min(c.done + 1, c.of)} of ${c.of}: ${c.step}` : "Waits its turn"}
                        </span>
                        {c.status === "building" && <progress max={c.of} value={c.done} aria-label={`${c.done} of ${c.of} steps`} />}
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}

          {b.art_queued > 0 && (
            <>
              <h3>Pictures</h3>
              <p className="muted">
                {b.art_queued} {b.art_queued === 1 ? "picture waits" : "pictures wait"} to be drawn
                {b.art_model === "off" ? " (drawing is off, so the game's own library fills them in)" : " while the model is quiet"}.
              </p>
            </>
          )}

          {!!b.step_seconds?.length && (
            <>
              <h3>Where world creation's time went</h3>
              {b.generation_seconds ? <p className="muted small">{secs(b.generation_seconds)} in all.</p> : null}
              <ul className="builder-list">
                {b.step_seconds.slice(0, 8).map((x) => (
                  <li key={x.step}>
                    <span className="builder-what">{x.label}</span>
                    <span className="muted small">{secs(x.seconds)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          <h3>Something went wrong?</h3>
          <p className="muted small">
            A bug report holds this world, the model's replies and your settings (not the LM Studio password), so one file shows what happened.
          </p>
          <a className="btn" href={`/api/worlds/${worldId}/bug-report`} download>
            Save a bug report
          </a>

          {b.recent.length > 0 && (
            <>
              <h3>Just finished</h3>
              <ul className="builder-list recent">
                {b.recent.map((r) => (
                  <RequestRow key={r.id} r={r} twoMachines={b.two_machines} now={now} />
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </div>
  );
}
