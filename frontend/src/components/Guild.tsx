// Guilds and cities (see app/play/guilds.py): ranks, bank, vault, manpower pool, guild
// quests and renown spent on city favours; the guild's city with taxes and happiness.
import { useEffect, useState } from "react";
import { api, type GuildView } from "../api";

type Act = (body: Parameters<typeof api.guildAct>[1]) => void;

const RANKS = ["leader", "officer", "member", "recruit"];

export function GuildPanel({ worldId, busy, inFight, onClose }: { worldId: string; busy: string | null; inFight: boolean; onClose: () => void }) {
  const [view, setView] = useState<GuildView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [gold, setGold] = useState(100);
  const [people, setPeople] = useState(5);
  const [pick, setPick] = useState("");
  useEffect(() => {
    api
      .guild(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);
  const act: Act = async (body) => {
    setError(null);
    try {
      setView(await api.guildAct(worldId, body));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const off = !!busy || inFight;
  const g = view?.guild;
  const high = g && (g.my_rank === "leader" || g.my_rank === "officer");
  return (
    <div className="gear-view guild-view">
      <header className="gear-head">
        <div>
          <h2>{g ? g.name : "Guild"}</h2>
          <p className="muted">
            {g
              ? `Founded in ${g.founded_in}. You are its ${g.my_rank}.`
              : "A guild shares a bank, a vault and people, takes on guild quests, and can raise a city with no building cap."}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Reading the charter…</p>}
      {view && !g && (
        <section>
          {view.invites.map((i) => (
            <p key={i.id}>
              You're invited to {i.name}.{" "}
              <button className="btn btn-small" disabled={off} onClick={() => act({ action: "join", target: i.id })}>
                Join
              </button>
            </p>
          ))}
          {view.town ? (
            <div className="squire-orders">
              <input value={name} maxLength={40} placeholder="Guild name" onChange={(e) => setName(e.target.value)} />
              <button className="btn" disabled={off || name.trim().length < 3} onClick={() => act({ action: "found", name })}>
                Found a guild in {view.town} ({view.found_cost} gold)
              </button>
            </div>
          ) : (
            <p className="muted">Found a guild in a town.</p>
          )}
        </section>
      )}
      {view && g && (
        <>
          <section>
            <h3>Members</h3>
            <ul className="renown-buffs">
              {g.members.map((m) => (
                <li key={m.id}>
                  <span>
                    {m.name} <span className="muted">{m.rank}</span>
                  </span>
                  {high && m.rank !== "leader" && (
                    <select
                      value={m.rank}
                      disabled={off}
                      aria-label={`Rank of ${m.name}`}
                      onChange={(e) => act({ action: "rank", target: m.id, rank: e.target.value })}
                    >
                      {RANKS.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                  )}
                </li>
              ))}
            </ul>
            {high && g.can_invite.length > 0 && (
              <p className="small">
                Invite:{" "}
                {g.can_invite.map((c) => (
                  <button key={c.id} className="btn btn-small" disabled={off} onClick={() => act({ action: "invite", target: c.id })}>
                    {c.name}
                  </button>
                ))}
              </p>
            )}
          </section>
          <section>
            <h3>Bank and vault</h3>
            <div className="squire-orders">
              <span>
                Bank: <strong>{g.bank}</strong> gold
              </span>
              <input type="number" min={1} value={gold} onChange={(e) => setGold(Math.max(1, Number(e.target.value) || 1))} aria-label="Gold" />
              <button className="btn btn-small" disabled={off} onClick={() => act({ action: "deposit", n: gold })}>
                Deposit
              </button>
              {high && (
                <button className="btn btn-small" disabled={off || g.bank < 1} onClick={() => act({ action: "withdraw", n: gold })}>
                  Withdraw
                </button>
              )}
            </div>
            <p className="small">
              Vault:{" "}
              {g.vault.length
                ? g.vault.map((i) => (
                    <span key={i.id} className="stock-lot">
                      {i.name}
                      {i.qty > 1 ? ` ×${i.qty}` : ""}{" "}
                      {g.my_rank !== "recruit" && (
                        <button className="btn btn-small" disabled={off} onClick={() => act({ action: "vault_out", target: i.id })}>
                          Take
                        </button>
                      )}
                    </span>
                  ))
                : "empty."}
            </p>
            <div className="squire-orders">
              <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Item to give">
                <option value="">Give an item to the vault…</option>
                {view.pack.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name}
                    {i.qty > 1 ? ` ×${i.qty}` : ""}
                  </option>
                ))}
              </select>
              <button className="btn btn-small" disabled={off || !pick} onClick={() => act({ action: "vault_in", target: pick })}>
                Give
              </button>
            </div>
            {view.manpower_on && (
              <div className="squire-orders">
                <span>
                  People: {g.manpower} ({g.manpower_free} free)
                </span>
                <input type="number" min={1} value={people} onChange={(e) => setPeople(Math.max(1, Number(e.target.value) || 1))} aria-label="People" />
                <button className="btn btn-small" disabled={off || view.idle_people < 1} onClick={() => act({ action: "donate", n: people })}>
                  Give from your {view.idle_people} idle
                </button>
              </div>
            )}
          </section>
          <section>
            <h3>Guild quests today</h3>
            <ul className="renown-buffs">
              {g.quests.map((q) => (
                <li key={q.id}>
                  <span className={q.done ? "muted" : undefined}>
                    {q.text} <span className="muted small">(+{q.renown} renown, +{q.gold} gold to the bank)</span>
                  </span>
                  {!q.done && (
                    <button className="btn btn-small" disabled={off} onClick={() => act({ action: "quest", target: q.id })}>
                      Do it
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3>
              Guild renown: {g.renown} ({g.renown_free} to spend)
            </h3>
            <ul className="renown-buffs">
              {g.buffs.map((b) => (
                <li key={b.id}>
                  <span>
                    {b.label} {b.rank}/{b.max}
                    {b.text && <span className="muted"> ({b.text})</span>}
                  </span>
                  {high && b.rank < b.max && (
                    <button className="btn btn-small" disabled={off || g.renown_free < b.cost} onClick={() => act({ action: "buff", target: b.id })}>
                      Raise ({b.cost})
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <p className="muted small">Favours apply in the guild's city.</p>
          </section>
          <section>
            <h3>City</h3>
            {g.city ? (
              <>
                <p>
                  <strong>{g.city.name}</strong>: {g.city.population} people · happiness {g.city.happiness} (heading for {g.city.aim}) ·
                  defence {g.city.defence} · taxes bring {g.city.income} gold a day
                </p>
                <div className="squire-orders">
                  <label>
                    Tax{" "}
                    <input
                      type="range"
                      min={0}
                      max={g.city.tax_max}
                      defaultValue={g.city.tax}
                      disabled={off}
                      onMouseUp={(e) => act({ action: "tax", n: Number((e.target as HTMLInputElement).value) })}
                      onKeyUp={(e) => act({ action: "tax", n: Number((e.target as HTMLInputElement).value) })}
                    />{" "}
                    {g.city.tax}%
                  </label>
                </div>
                <p className="muted small">High taxes make people unhappy; unhappy cities shrink, happy ones grow. Build walls and a guild hall there.</p>
              </>
            ) : g.my_rank === "leader" && view.villages.length ? (
              <p>
                Charter a village as the guild's city:{" "}
                {view.villages.map((v) => (
                  <button key={v.id} className="btn btn-small" disabled={off} onClick={() => act({ action: "charter", target: v.id })}>
                    {v.name}
                  </button>
                ))}
              </p>
            ) : (
              <p className="muted">The guild leader can charter one of their villages as the guild's city.</p>
            )}
          </section>
          {g.log.length > 0 && (
            <details>
              <summary>Guild log</summary>
              <ul className="small">
                {g.log.map((l, i) => (
                  <li key={i}>
                    Day {l.day}: {l.text}
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p>
            <button className="btn btn-small" disabled={off} onClick={() => act({ action: "leave" })}>
              Leave the guild
            </button>
          </p>
        </>
      )}
    </div>
  );
}
