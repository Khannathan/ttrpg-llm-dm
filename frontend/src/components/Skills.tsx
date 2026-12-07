// Skills: the twelve trades a hero trains by doing, on a timer the game keeps (see
// app/skills/). Gathering happens on your tile; banks are in every settlement.
import { useEffect, useState } from "react";
import { api, listen, type BankItem, type SkillOption, type SkillsView } from "../api";
import { useIsHost } from "../account";

const MINUTES = [5, 10, 15, 30];
const GROUPS: { group: "gathering" | "making" | "other"; title: string }[] = [
  { group: "gathering", title: "Gathering" },
  { group: "making", title: "Making" },
  { group: "other", title: "Other" },
];

function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function SkillsPanel({ worldId, heroId, onClose }: { worldId: string; heroId: string; onClose: () => void }) {
  const [view, setView] = useState<SkillsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [minutes, setMinutes] = useState(10);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [skew, setSkew] = useState(0); // server clock minus ours
  const isHost = useIsHost();

  const take = (v: SkillsView) => {
    setView(v);
    setSkew(v.now - Date.now() / 1000);
  };
  const load = () => api.skills(worldId).then(take).catch((e) => setError(e.message));
  useEffect(() => {
    load();
    return listen(worldId, (e) => {
      if (e.kind === "skills" && e.hero === heroId) load();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, heroId]);

  const active = view?.training?.status === "active";
  useEffect(() => {
    if (!active) return;
    const tick = setInterval(() => setNow(Date.now() / 1000), 1000);
    const poll = setInterval(load, 8000); // the ticker also tells us, but don't rely on it
    return () => {
      clearInterval(tick);
      clearInterval(poll);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const act = async (fn: () => Promise<SkillsView>) => {
    setBusy(true);
    setError(null);
    try {
      take(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const nameMaterials = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.nameMaterials(worldId);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (!view)
    return (
      <div className="gear-view skills-view">
        {error ? <div className="error">{error}</div> : <p className="muted">Looking over your trades…</p>}
      </div>
    );

  const t = view.training;
  const serverNow = now + skew;
  const left = t ? t.until - serverNow : 0;
  const span = t ? t.until - t.started : 1;
  const here = view.here;
  const bySkill = here.reduce<Record<string, SkillOption[]>>((acc, o) => ((acc[o.skill] ??= []).push(o), acc), {});
  const materials = view.inventory.filter((i) => i.kind === "material");

  return (
    <div className="gear-view skills-view">
      <header className="gear-head">
        <div>
          <h2>Skills</h2>
          <p className="muted">
            Total level {view.total_level}. Train by doing: pick something to do here and the game keeps at it while you
            play, for up to 30 minutes. Skills never change your fighting numbers, but what you gather and make will.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}

      {t && active && (
        <section className="training-card" aria-live="polite">
          <div className="training-top">
            <strong>{t.label}</strong>
            <span className="muted small num">{clock(left)} left</span>
          </div>
          <div className="hp-bar" role="progressbar" aria-valuenow={Math.round(100 * (1 - left / span))} aria-valuemin={0} aria-valuemax={100}>
            <span style={{ width: `${Math.min(100, Math.max(0, 100 * (1 - left / span)))}%` }} />
          </div>
          <p className="small">
            {t.gold ? `${t.gold} gold` : `${t.made} made`} from {t.tries} tries, {Math.round(t.xp)} XP so far.
          </p>
          <button className="btn" disabled={busy} onClick={() => act(() => api.stopTraining(worldId))}>
            Stop
          </button>
        </section>
      )}
      {t && !active && t.reason && (
        <p className="muted small">
          Last time: {t.label}, {t.gold ? `${t.gold} gold` : `${t.made} made`}, {Math.round(t.xp)} XP. {t.reason}
        </p>
      )}

      <section>
        <h3>Here</h3>
        {!view.started && <p className="muted">Set out on your adventure first.</p>}
        {view.started && view.fighting && <p className="muted">Not in the middle of a fight.</p>}
        {view.started && !view.fighting && here.length === 0 && (
          <p className="muted">Nothing to train on this tile. Try the hills for ore, the woods for timber, or a town.</p>
        )}
        {view.started && !view.fighting && here.length > 0 && (
          <>
            <label className="small minutes-pick">
              For{" "}
              <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
                {MINUTES.map((m) => (
                  <option key={m} value={m}>
                    {m} minutes
                  </option>
                ))}
              </select>
            </label>
            <ul className="item-list skill-options">
              {Object.entries(bySkill).map(([sid, opts]) => (
                <li key={sid}>
                  <span className="standing-name">{opts[0].skill_name}</span>
                  <div className="skill-choices">
                    {opts.map((o) => (
                      <button
                        key={o.tier}
                        className="btn"
                        disabled={busy || !o.ok || active}
                        title={o.ok ? `${Math.round(o.chance * 100)}% each try, a try every ${o.seconds}s, ${o.xp} XP each` : o.why}
                        onClick={() => act(() => api.train(worldId, o.skill, o.tier, minutes))}
                      >
                        {o.label}
                        <span className="muted small"> {o.ok ? `${Math.round(o.chance * 100)}%, ${o.xp} XP` : `level ${o.need}`}</span>
                      </button>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      {GROUPS.map(({ group, title }) => (
        <section key={group}>
          <h3>{title}</h3>
          <ul className="skill-grid">
            {view.skills
              .filter((s) => s.group === group)
              .map((s) => (
                <li key={s.id} title={s.text}>
                  <div className="skill-top">
                    <span>{s.name}</span>
                    <strong className="num">{s.level}</strong>
                  </div>
                  <div className="hp-bar mid" aria-label={`${s.name}: ${s.pct}% to the next level`}>
                    <span style={{ width: `${s.pct}%` }} />
                  </div>
                  <span className="muted small num">
                    {s.level >= 99 ? `${s.xp.toLocaleString()} XP` : `${s.xp.toLocaleString()} / ${s.next_xp.toLocaleString()} XP`}
                  </span>
                  {!s.trainable && <span className="muted small"> (coming soon)</span>}
                </li>
              ))}
          </ul>
        </section>
      ))}

      <section>
        <h3>
          Your pack <span className="muted small num">{view.pack.used} / {view.pack.slots}</span>
        </h3>
        {materials.length === 0 && <p className="muted small">No materials yet.</p>}
        <Stacks
          items={materials}
          action={view.bank.open ? "Bank" : undefined}
          busy={busy}
          onAct={(i) => act(() => api.bank(worldId, "deposit", i.id))}
        />
      </section>

      <section>
        <h3>Your bank</h3>
        <p className="muted small">
          {view.bank.open
            ? `The bank in ${view.bank.town}. Every settlement's bank holds the same vault, shared by all your heroes here.`
            : "Banks are in settlements. You can see what's in yours from anywhere."}
        </p>
        {view.bank.items.length === 0 && <p className="muted small">Empty.</p>}
        <Stacks
          items={view.bank.items}
          action={view.bank.open ? "Take" : undefined}
          busy={busy}
          onAct={(i) => act(() => api.bank(worldId, "withdraw", i.id))}
        />
      </section>

      {isHost && !view.materials_named && (
        <section>
          <h3>This world's materials</h3>
          <p className="muted small">
            This world was made before skills, so its ores, woods, fish and herbs have plain names. The world-building model
            can name them to fit (about a minute).
          </p>
          <button className="btn" disabled={busy} onClick={nameMaterials}>
            Name this world's materials
          </button>
        </section>
      )}
    </div>
  );
}

function Stacks({ items, action, busy, onAct }: { items: BankItem[]; action?: string; busy: boolean; onAct: (i: BankItem) => void }) {
  if (!items.length) return null;
  return (
    <ul className="item-list stacks">
      {items.map((i) => (
        <li key={i.id}>
          <span>
            {i.name} <span className="muted num">× {i.qty}</span>
          </span>
          {action && (
            <button className="btn" disabled={busy} onClick={() => onAct(i)}>
              {action}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
