// How the world sees you: people, factions and towns, with what changed their minds.
import { useEffect, useState } from "react";
import { api, type Standing } from "../api";
import { ApprovalBar } from "./Companion";

const GROUPS: { kind: Standing["kind"]; title: string }[] = [
  { kind: "settlement", title: "Towns" },
  { kind: "faction", title: "Factions" },
  { kind: "npc", title: "People" },
];

// What a town's view of you means in play (the code applies these, see reputation.py).
const IN_TOWN: Record<string, string> = {
  revered: "Best prices, and people go out of their way to help.",
  trusted: "Better prices, and a warm welcome.",
  friendly: "Slightly better prices.",
  unfriendly: "Higher prices, and cold looks.",
  hostile: "Much higher prices, and no one here will join you.",
  hated: "Shops refuse you, and the guards may come for you.",
};

function consequence(r: Standing): string | null {
  if (r.kind === "settlement") return IN_TOWN[r.tier] ?? null;
  if (r.kind === "faction" && r.tier !== "neutral")
    return r.affinity > 0 ? "Towns they rule treat you a little better." : "Towns they rule treat you a little worse.";
  return null;
}

function signed(n: number) {
  return n > 0 ? `+${n}` : `${n}`;
}

export function StandingView({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const [rows, setRows] = useState<Standing[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.standing(worldId).then(setRows).catch((e) => setError(e.message));
  }, [worldId]);

  // Where your name carries furthest, for good or ill.
  const fame = rows?.reduce<Standing | null>((best, r) => (r.notoriety > (best?.notoriety ?? 0) ? r : best), null);

  return (
    <div className="gear-view standing-view">
      <header className="gear-head">
        <div>
          <h2>Your standing</h2>
          <p className="muted">
            {fame && fame.notoriety >= 10
              ? `You are ${fame.fame} ${fame.kind === "settlement" ? "in" : fame.kind === "faction" ? "among" : "to"} ${fame.name}. `
              : "Few people know your name yet. "}
            What you do changes how people, factions and towns treat you.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!rows && !error && <p className="muted">Asking around…</p>}
      {rows && rows.length === 0 && <p className="muted">No one has formed an opinion of you yet.</p>}
      {rows &&
        GROUPS.map(({ kind, title }) => {
          const list = rows.filter((r) => r.kind === kind);
          if (!list.length) return null;
          return (
            <section key={kind}>
              <h3>{title}</h3>
              <ul className="standing-list">
                {list.map((r) => (
                  <li key={r.id}>
                    <div className="standing-top">
<span className="standing-name">{r.name}</span>
                      <span className={`tier tier-${r.tier}`}>{r.tier}</span>
                      <span className="muted small num">{signed(r.affinity)}</span>
                    </div>
                    <ApprovalBar value={r.affinity} label={`${r.name}: how they feel about you`} />
                    {consequence(r) && <p className="small muted standing-effect">{consequence(r)}</p>}
                    {r.history.length > 0 && (
                      <ul className="standing-history small">
                        {[...r.history].reverse().map((h, i) => (
                          <li key={i}>
                            <span className={`num ${h.change > 0 ? "up" : "down"}`}>{signed(h.change)}</span> {h.note}
                            <span className="muted"> (day {h.day})</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
    </div>
  );
}
