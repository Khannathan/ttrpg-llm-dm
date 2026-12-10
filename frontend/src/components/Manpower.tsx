// Manpower (see app/play/manpower.py): one number of people who work and fight for you.
// Recruit in towns, free captives, win over named leaders, hire mercenaries; put people on
// jobs within your command; collect what gathering and hunting parties bring in.
import { useEffect, useState } from "react";
import { api, type ManpowerView } from "../api";

export function ManpowerPanel({
  worldId,
  busy,
  inFight,
  onClose,
}: {
  worldId: string;
  busy: string | null;
  inFight: boolean;
  onClose: () => void;
}) {
  const [view, setView] = useState<ManpowerView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [n, setN] = useState(5);
  const [jobs, setJobs] = useState<Record<string, number>>({});
  useEffect(() => {
    api
      .manpower(worldId)
      .then((v) => {
        setView(v);
        setJobs(Object.fromEntries(v.jobs.map((j) => [j.id, j.n])));
      })
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);
  const act = async (fn: () => Promise<ManpowerView>) => {
    setError(null);
    try {
      const v = await fn();
      setView(v);
      setJobs(Object.fromEntries(v.jobs.map((j) => [j.id, j.n])));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const off = !!busy || inFight;
  const perDay = view ? view.costs.wages + view.costs.mercs + view.costs.food : 0;
  const onJobs = view ? view.jobs.reduce((a, j) => a + j.n, 0) : 0;
  return (
    <div className="gear-view manpower-view">
      <header className="gear-head">
        <div>
          <h2>Manpower</h2>
          <p className="muted">
            Your people build, gather, hunt, staff and fight. They cost wages and food every day (shown in upkeep); leave
            them unpaid and morale falls until they walk away.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Counting heads…</p>}
      {view && (
        <>
          <section className="manpower-sum">
            <p>
              <strong>{view.total}</strong> in all: {view.people} people, {view.mercs} mercenaries, {view.leaders.length} leaders ·{" "}
              {view.idle} idle · morale <span className={view.morale < 40 ? "hungry" : undefined}>{view.morale}</span> · costs{" "}
              {perDay} gold a day
            </p>
            <p className="muted small">
              You can command {view.command} people on jobs ({onJobs} now). Each leader or companion lets you command more.
            </p>
          </section>
          <section>
            <h3>Jobs</h3>
            <ul className="manpower-jobs">
              {view.jobs.map((j) => (
                <li key={j.id}>
                  <span>{j.label}</span>
                  <input
                    type="number"
                    min={0}
                    value={jobs[j.id] ?? 0}
                    aria-label={`${j.label} workers`}
                    onChange={(e) => setJobs({ ...jobs, [j.id]: Math.max(0, Number(e.target.value) || 0) })}
                  />
                  <button
                    className="btn btn-small"
                    disabled={off || (jobs[j.id] ?? 0) === j.n}
                    onClick={() => act(() => api.manpowerAct(worldId, "assign", jobs[j.id] ?? 0, j.id))}
                  >
                    Set
                  </button>
                </li>
              ))}
            </ul>
            <p className="muted small">
              Gathering and hunting parties work the land where you set them. Building, staffing and the army come into use
              with buildings, guilds and armies.
            </p>
          </section>
          <section>
            <h3>Stores</h3>
            {view.stores.length ? (
              <>
                <p>{view.stores.map((s) => `${s.qty} ${s.name}`).join(", ")}</p>
                <button className="btn" disabled={off} onClick={() => act(() => api.manpowerAct(worldId, "collect"))}>
                  Take it all
                </button>
              </>
            ) : (
              <p className="muted">Nothing brought in yet.</p>
            )}
          </section>
          <section>
            <h3>Grow your numbers</h3>
            <div className="squire-orders">
              <label>
                <input type="number" min={1} value={n} onChange={(e) => setN(Math.max(1, Number(e.target.value) || 1))} /> people
              </label>
              <button
                className="btn"
                disabled={off || !view.town || view.room_today < 1}
                title={!view.town ? "Recruit in a town" : undefined}
                onClick={() => act(() => api.manpowerAct(worldId, "recruit", n))}
              >
                Recruit ({view.recruit_cost} gold each{view.town ? `, ${view.room_today} willing today` : ""})
              </button>
              <button className="btn" disabled={off || !view.town} onClick={() => act(() => api.manpowerAct(worldId, "mercs", n))}>
                Hire mercenaries ({view.merc_cost} gold each)
              </button>
              <button className="btn" disabled={off || view.idle < 1} onClick={() => act(() => api.manpowerAct(worldId, "dismiss", n))}>
                Let people go
              </button>
            </div>
            {view.captives.length > 0 && (
              <p>
                Captives: {view.captives.join(", ")}.{" "}
                <button className="btn btn-small" disabled={off} onClick={() => act(() => api.manpowerAct(worldId, "free"))}>
                  Set them free (some may stay)
                </button>
              </p>
            )}
          </section>
          <section>
            <h3>Leaders</h3>
            {view.leaders.length ? (
              <ul>
                {view.leaders.map((l) => (
                  <li key={l.id}>
                    {l.name} <span className="muted">{l.role}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No one leads for you yet.</p>
            )}
            {view.people_here.filter((p) => !p.leads).length > 0 && (
              <>
                <h4>People here</h4>
                <ul>
                  {view.people_here
                    .filter((p) => !p.leads)
                    .map((p) => (
                      <li key={p.id}>
                        {p.name} <span className="muted">{p.role}</span>{" "}
                        <button
                          className="btn btn-small"
                          disabled={off || !p.willing}
                          title={p.willing ? "A Persuasion check" : `They need to like you more (affinity ${view.convince_at}+)`}
                          onClick={() => act(() => api.manpowerConvince(worldId, p.id))}
                        >
                          Ask them to lead
                        </button>
                      </li>
                    ))}
                </ul>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
