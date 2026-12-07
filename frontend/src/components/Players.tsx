// The host's view of who plays in this world: invite codes, who's here, removing someone.
import { useEffect, useState } from "react";
import { accounts, listen, type Invite, type Member } from "../api";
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
      </div>
    </div>
  );
}
