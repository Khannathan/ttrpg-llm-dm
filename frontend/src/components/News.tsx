// The notice board: what the world has been doing while you were busy, and Pass time.
import { useEffect, useState } from "react";
import { api, type WorldOverview } from "../api";

const PACE: Record<string, string> = {
  still: "This world waits for you: nothing happens while you rest.",
  slow: "Now and then, something happens while you rest.",
  normal: "Each rest, the world moves a little.",
  fast: "This world is restless: wars, plagues and feuds come often.",
};

function Pips({ value, max, label }: { value: number; max: number; label: string }) {
  return (
    <span className="pips" role="img" aria-label={`${label}: ${value} of ${max}`}>
      {Array.from({ length: max }, (_, i) => (
        <span key={i} className={i < value ? "on" : ""} />
      ))}
    </span>
  );
}

export function NewsView({
  worldId,
  inTown,
  busy,
  onPassTime,
  onClose,
  refresh,
}: {
  worldId: string;
  inTown: boolean;
  busy: boolean;
  onPassTime: (days: number) => void;
  onClose: () => void;
  refresh: number;
}) {
  const [world, setWorld] = useState<WorldOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState(3);
  useEffect(() => {
    api.worldNews(worldId).then(setWorld).catch((e) => setError(e.message));
  }, [worldId, refresh]);

  return (
    <div className="gear-view news-view">
      <header className="gear-head">
        <div>
          <h2>News of the world</h2>
          <p className="muted">{world ? PACE[world.settings.world_pace] : "Listening for news…"}</p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}

      {inTown && (
        <form
          className="pass-time"
          onSubmit={(e) => {
            e.preventDefault();
            onPassTime(days);
          }}
        >
          <label htmlFor="days">Wait in town for</label>
          <input id="days" type="number" min={1} max={14} value={days} onChange={(e) => setDays(Math.max(1, Math.min(14, Number(e.target.value) || 1)))} />
          <span>{days === 1 ? "day" : "days"}</span>
          <button className="btn" type="submit" disabled={busy}>
            {busy ? "Waiting…" : "Pass time"}
          </button>
          <span className="muted small">
            You heal and recover, and pay 1 gold a day each for lodging. Only while nobody else is in the world: otherwise time
            passes on its own, a day for every hour of real time.
          </span>
        </form>
      )}

      {world && (
        <div className="news-cols">
          <section>
            <h3>The notice board</h3>
            {world.news.length === 0 ? (
              <p className="muted">No news yet. The world moves on each day: one passes every hour of real time while anyone is here.</p>
            ) : (
              <ul className="news-list">
                {world.news.map((n, i) => (
                  <li key={i} className={`news-${n.kind}`}>
                    <span className="news-day num">Day {n.day}</span>
                    <span>{n.text}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section>
            {world.wars.length > 0 && (
              <>
                <h3>At war</h3>
                <ul className="war-list">
                  {world.wars.map((w) => (
                    <li key={`${w.a}-${w.b}`}>
                      {w.a_name} against {w.b_name} <span className="muted small">since day {w.since}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <h3>Towns</h3>
            <ul className="town-list">
              {world.towns.map((t) => (
                <li key={t.id} className={t.status === "ruined" ? "ruined" : ""}>
                  <div className="town-top">
                    <span className="town-name">{t.name}</span>
                    {t.status === "ruined" ? (
                      <span className="muted small">in ruins</span>
                    ) : (
                      <Pips value={t.prosperity} max={5} label="Prosperity" />
                    )}
                  </div>
                  <p className="small muted">
                    {t.ruler ? `Held by ${t.ruler}.` : "Answers to no faction."}
                    {t.effects.length > 0 && ` Living through ${t.effects.map((e) => e.label).join(", ")}.`}
                  </p>
                </li>
              ))}
            </ul>
            {world.factions.length > 0 && (
              <>
                <h3>Factions</h3>
                <ul className="town-list">
                  {world.factions.map((f) => (
                    <li key={f.id}>
                      <div className="town-top">
                        <span className="town-name">{f.name}</span>
                        <Pips value={f.power} max={10} label="Power" />
                      </div>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
