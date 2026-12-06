// How the world sees you: people, factions and towns, with what changed their minds.
import { useEffect, useState } from "react";
import { api, type PlayState, type Standing } from "../api";
import { ApprovalBar } from "./Companion";

const GROUPS: { kind: Standing["kind"]; title: string }[] = [
  { kind: "settlement", title: "Towns" },
  { kind: "faction", title: "Factions" },
  { kind: "npc", title: "People" },
];

// What a town's view of you means in play (the code applies these, see reputation.py).
const IN_TOWN: Record<string, string> = {
  revered: "Best prices, and the shop's back room shows you its rare pieces.",
  trusted: "Better prices, and the shop shows you wares it keeps under the counter.",
  friendly: "Slightly better prices.",
  unfriendly: "Higher prices, and cold looks.",
  hostile: "Much higher prices, no one here will join you, and fewer people ask for your help.",
  hated: "Shops refuse you, the gates are shut to you, and they've put a price on your head.",
};

function consequence(r: Standing): string | null {
  if (r.kind === "settlement") {
    if (r.affinity <= -80) return "The watch attacks you on sight, the gates are shut, and bounty hunters are on your trail.";
    return IN_TOWN[r.tier] ?? null;
  }
  if (r.kind === "faction") {
    if (r.affinity >= 60) return "Their people may turn up to fight at your side. Towns they rule treat you better.";
    if (r.wanted) return "They've put a price on your head: bounty hunters may find you on the road.";
    if (r.tier !== "neutral")
      return r.affinity > 0 ? "Towns they rule treat you a little better." : "Towns they rule treat you a little worse.";
  }
  if (r.kind === "npc" && r.affinity <= -30) return "They won't ask you for help.";
  return null;
}

function signed(n: number) {
  return n > 0 ? `+${n}` : `${n}`;
}

export function StandingView({
  worldId,
  gold,
  onState,
  onClose,
}: {
  worldId: string;
  gold: number;
  onState: (s: PlayState) => void;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<Standing[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    api.standing(worldId).then(setRows).catch((e) => setError(e.message));
  }, [worldId]);

  const payFine = async (r: Standing) => {
    setBusy(r.id);
    setError(null);
    try {
      const done = await api.payFine(worldId, r.id);
      setRows(done.standing);
      onState(done.state);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const titles = rows?.filter((r) => r.title) ?? [];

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
          {titles.length > 0 && (
            <p className="titles">
              {titles.map((t) => (
                <span key={t.id} className="title-badge">
                  {t.title}
                </span>
              ))}
            </p>
          )}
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
                      {r.wanted && <span className="tag wanted">wanted</span>}
                      <span className={`tier tier-${r.tier}`}>{r.tier}</span>
                      <span className="muted small num">{signed(r.affinity)}</span>
                    </div>
                    <ApprovalBar value={r.affinity} label={`${r.name}: how they feel about you`} />
                    {consequence(r) && <p className="small muted standing-effect">{consequence(r)}</p>}
                    {r.fine && (
                      <p className="fine small">
                        <button
                          className="btn"
                          disabled={!!busy || !r.fine.ready || r.fine.cost > gold}
                          title={
                            !r.fine.ready
                              ? `You paid them recently. Try again on day ${r.fine.next_day}.`
                              : r.fine.cost > gold
                                ? "Not enough gold"
                                : undefined
                          }
                          onClick={() => payFine(r)}
                        >
                          {busy === r.id ? "Paying…" : `Pay a fine (${r.fine.cost} gold)`}
                        </button>
                        <span className="muted">
                          {" "}
                          {r.fine.ready
                            ? `Settles some of the ill will: ${signed(r.affinity)} becomes ${signed(r.fine.after)}.`
                            : `They'll hear you out again on day ${r.fine.next_day}.`}
                        </span>
                      </p>
                    )}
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
