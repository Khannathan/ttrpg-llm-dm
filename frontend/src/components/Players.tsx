// The host's view of who plays in this world: invite codes, who's here, removing someone.
import { useEffect, useState } from "react";
import { accounts, api, listen, type Invite, type Member, type Backup } from "../api";
import { useMe } from "../account";

function when(t: number | null) {
  if (!t) return "";
  return new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function Players({ worldId }: { worldId: string }) {
  const me = useMe();
  const [members, setMembers] = useState<Member[] | null>(null);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const load = () =>
    accounts
      .members(worldId)
      .then((r) => {
        setMembers(r.members);
        setInvites(r.invites);
      })
      .catch((e) => setError(e.message));

  useEffect(() => {
    load();
    // Keep "here now" fresh as people come and go.
    return listen(worldId, (e) => {
      if (e.kind === "presence") load();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);

  const share = me?.server.share_url ?? null;
  const link = (code: string) => (share ? `${share.replace(/\/$/, "")}/#/join/${code}` : null);

  const make = async () => {
    setError(null);
    try {
      await accounts.invite(worldId);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const copy = async (text: string, code: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(code);
    } catch {
      setCopied(null);
    }
  };
  const revoke = async (code: string) => {
    await accounts.revoke(worldId, code).catch((e) => setError(e.message));
    load();
  };
  const remove = async (m: Member) => {
    if (!window.confirm(`Remove ${m.name} from this world? Their heroes stay, and you can invite them again.`)) return;
    await accounts.remove(worldId, m.id).catch((e) => setError(e.message));
    load();
  };

  const sendHome = async (m: Member) => {
    if (!window.confirm(`Send ${m.name} home? They're logged out now and can log back in.`)) return;
    await accounts.sendHome(worldId, m.id).catch((e) => setError(e.message));
    load();
  };

  const open = invites.filter((i) => !i.used_by && !i.expired);
  const cap = me?.server.max_players;

  return (
    <div className="page">
      <div className="measure">
        <h1>Players</h1>
        <p className="lede">
          Friends join this world with an invite code. Each code works once.{" "}
          {cap ? `Up to ${cap} people can be online at once, you included.` : "There's no limit on players online right now."}
        </p>
        {!share && (
          <div className="notice">
            Friends can't reach the game yet. Close it and start it with <strong>host.bat</strong>, which opens it to your Tailscale network
            and shows the address to share.
          </div>
        )}
        <section className="section">
          <h2>Invite a friend</h2>
          <button className="btn btn-primary" onClick={make}>
            Make an invite code
          </button>
          {open.length > 0 && (
            <ul className="invite-list">
              {open.map((i) => {
                const url = link(i.code);
                return (
                  <li key={i.code}>
                    <code className="invite-code">{i.code}</code>
                    <span className="muted"> · works until {when(i.expires_at)}</span>
                    <div className="invite-actions">
                      {url && (
                        <button className="btn btn-quiet" onClick={() => copy(url, i.code)}>
                          {copied === i.code ? "Link copied" : "Copy join link"}
                        </button>
                      )}
                      <button className="btn btn-quiet btn-danger" onClick={() => revoke(i.code)}>
                        Cancel code
                      </button>
                    </div>
                    {url && <div className="hint">{url}</div>}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        {error && <div className="error">{error}</div>}
        <section className="section">
          <h2>In this world</h2>
          {members === null ? (
            <p className="muted">Loading…</p>
          ) : (
            <ul className="member-list">
              {members.map((m) => (
                <li key={m.id}>
                  <span className={`presence ${m.here ? "here" : m.online ? "online" : ""}`} aria-hidden="true" />
                  <strong>{m.name}</strong>
                  {m.role === "host" && <span className="muted"> (host)</span>}
                  <span className="muted">
                    {" "}
                    · {m.here ? "here now" : m.online ? "online" : m.last_seen ? `last seen ${when(m.last_seen)}` : "not seen yet"}
                    {m.characters.length > 0 && ` · plays ${m.characters.join(", ")}`}
                  </span>
                  {m.role !== "host" && m.online && (
                    <button className="btn btn-quiet" onClick={() => sendHome(m)}>
                      Send home
                    </button>
                  )}
                  {m.role !== "host" && (
                    <button className="btn btn-quiet btn-danger" onClick={() => remove(m)}>
                      Remove
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
        <Backups worldId={worldId} />
      </div>
    </div>
  );
}

function ago(t: number) {
  const m = Math.round((Date.now() / 1000 - t) / 60);
  if (m < 1) return "just now";
  if (m < 90) return `${m} min ago`;
  return when(t);
}

/** The host's safety nets: a backup every 10 minutes (the last hour) and one a day. */
function Backups({ worldId }: { worldId: string }) {
  const [list, setList] = useState<Backup[] | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () =>
    api
      .backups(worldId)
      .then(setList)
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);
  const restore = async (s: Backup) => {
    setBusy(true);
    setError(null);
    try {
      await api.restoreBackup(worldId, s.id);
      setNote(`The world is back to ${ago(s.created_at)}. Everyone online was moved back too.`);
      setConfirm(null);
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const recent = list?.filter((s) => s.kind === "recent") ?? [];
  const daily = list?.filter((s) => s.kind === "daily") ?? [];
  const undo = list?.filter((s) => s.kind === "before_restore") ?? [];
  const row = (s: Backup) => (
    <li key={s.id}>
      <strong>{ago(s.created_at)}</strong>
      <span className="muted"> · day {s.day}</span>
      {confirm === s.id ? (
        <>
          <button className="btn btn-danger" disabled={busy} onClick={() => restore(s)}>
            {busy ? "Turning back…" : "Yes, turn the world back"}
          </button>
          <button className="btn btn-quiet" onClick={() => setConfirm(null)}>
            Keep playing
          </button>
        </>
      ) : (
        <button className="btn btn-quiet" disabled={busy} onClick={() => setConfirm(s.id)}>
          Go back to this
        </button>
      )}
    </li>
  );
  return (
    <section className="section">
      <h2>Backups and undo</h2>
      <p className="muted">
        The game backs the world up every 10 minutes while anyone is in it (the last hour is kept) and once a day (the last 14 days).
        Going back moves everyone: their screens reload at that moment. There is no rewind for players. The present is backed
        up first, so a restore can be undone from "Before a restore" below.
      </p>
      {error && <div className="error">{error}</div>}
      {note && <p className="notice">{note}</p>}
      <h3>Undo the last hour</h3>
      {recent.length === 0 ? <p className="muted small">None yet: the first comes a few seconds after someone opens the world.</p> : <ul className="member-list">{recent.map(row)}</ul>}
      <h3>Daily backups</h3>
      {daily.length === 0 ? <p className="muted small">None yet.</p> : <ul className="member-list">{daily.map(row)}</ul>}
      {undo.length > 0 && (
        <>
          <h3>Before a restore</h3>
          <ul className="member-list">{undo.map(row)}</ul>
        </>
      )}
    </section>
  );
}
