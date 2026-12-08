// Parties: who you travel with, who else stands on this tile, and the group's turn.
import { useCallback, useEffect, useState } from "react";
import { api, listen, type Gathering, type PartyRoster, type PlayState } from "../api";

/** The hero's party and who's around, kept fresh as people come, go and invite. */
export function usePartyRoster(worldId: string, adventure: string | null) {
  const [roster, set] = useState<PartyRoster | null>(null);
  const refresh = useCallback(() => {
    api
      .party(worldId)
      .then(set)
      .catch(() => {});
  }, [worldId]);
  useEffect(() => {
    refresh();
    // Presence changes without events (someone closing their laptop): look again now and then.
    const every = window.setInterval(refresh, 20000);
    const stop = listen(worldId, (e) => {
      if (e.kind === "party" || e.kind === "presence" || (e.kind === "changed" && e.area === "play")) refresh();
    });
    return () => {
      window.clearInterval(every);
      stop();
    };
  }, [worldId, adventure, refresh]);
  return { roster, refresh, set };
}

export function PartyPanel({
  worldId,
  roster,
  busy,
  onState,
  onRoster,
  onError,
  onTrade,
}: {
  worldId: string;
  roster: PartyRoster | null;
  busy: boolean;
  onState: (s: PlayState) => void;
  onRoster: (r: PartyRoster) => void;
  onError: (e: string | null) => void;
  onTrade?: (heroId: string) => void;
}) {
  const [working, setWorking] = useState(false);
  if (!roster) return null;
  const inParty = !!roster.id;
  const leader = roster.members[0];
  const leading = !!roster.id && roster.me === roster.id;
  const act = async <T,>(fn: () => Promise<T>, then: (r: T) => void) => {
    setWorking(true);
    onError(null);
    try {
      then(await fn());
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setWorking(false);
    }
  };
  if (!inParty && !roster.here.length && !roster.invite) return null;
  return (
    <section className="party-panel" aria-label="Party">
      {roster.invite && (
        <div className="party-invite" role="alert">
          <p>
            <strong>{roster.invite.from_name}</strong> asks you to join their party. You'd share their story, and the DM
            would answer you together.
          </p>
          <div className="row">
            <button className="btn btn-primary" disabled={working || busy} onClick={() => act(() => api.partyAccept(worldId), onState)}>
              Join them
            </button>
            <button className="btn" disabled={working} onClick={() => act(() => api.partyDecline(worldId), onRoster)}>
              Not now
            </button>
          </div>
        </div>
      )}
      {inParty && (
        <>
          <h3 className="side-head">Your party</h3>
          <ul className="party-list">
            {roster.members.map((m) => (
              <li key={m.id}>
                <span className={`dot ${m.online ? "on" : "off"}`} title={m.online ? "Playing now" : "Away"} />
                <span className="party-name">{m.name}</span>
                <span className="muted small">
                  {m === leader ? "leads · " : ""}L{m.level} {m.class}
                  {m.card_power != null ? ` · CP ${m.card_power}` : ""}
                  {m.hp != null && m.max_hp ? ` · ${m.hp}/${m.max_hp} HP` : ""}
                </span>
                {onTrade && m.id !== roster.me && m.online && (
                  <button className="btn btn-small" disabled={working || busy} onClick={() => onTrade(m.id)}>
                    Trade
                  </button>
                )}
              </li>
            ))}
          </ul>
          <button className="btn btn-small" disabled={working || busy} onClick={() => act(() => api.partyLeave(worldId), onState)}>
            {leading ? "Break up the party" : "Leave the party"}
          </button>
        </>
      )}
      {roster.here.length > 0 && (
        <>
          <h3 className="side-head">Here with you</h3>
          <ul className="party-list">
            {roster.here.map((h) => (
              <li key={h.id}>
                <span className={`dot ${h.online ? "on" : "off"}`} title={h.online ? "Playing now" : "Away"} />
                <span className="party-name">{h.name}</span>
                <span className="muted small">
                  L{h.level} {h.race} {h.class}
                  {h.party ? " · in a party" : ""}
                </span>
                {onTrade && h.online && (
                  <button className="btn btn-small" disabled={working || busy} onClick={() => onTrade(h.id)}>
                    Trade
                  </button>
                )}
                {!h.party && roster.room > 0 && (
                  <button
                    className="btn btn-small"
                    disabled={working || busy}
                    onClick={() =>
                      act(
                        () => api.partyInvite(worldId, h.id),
                        (r) => {
                          onRoster(r);
                          onError(null);
                        },
                      )
                    }
                  >
                    Invite
                  </button>
                )}
              </li>
            ))}
          </ul>
          {roster.room <= 0 && <p className="muted small">Your party is full: four at most, companions included.</p>}
        </>
      )}
    </section>
  );
}

/** Everyone's actions this turn, while the DM waits for the rest of the party. */
export function GatheringBar({ g, me, onNow, onTakeBack }: { g: Gathering; me: string; onNow: () => void; onTakeBack: () => void }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(t);
  }, []);
  const left = Math.max(0, Math.round(g.deadline - now));
  const mine = g.actions.some((a) => a.hero === me);
  return (
    <div className="gathering" aria-live="polite">
      <ul>
        {g.actions.map((a) => (
          <li key={a.hero}>
            <strong>{a.name}:</strong> {a.text}
          </li>
        ))}
      </ul>
      <p className="muted small">
        {g.waiting_for.length ? `Waiting for ${g.waiting_for.join(" and ")}. ` : ""}
        The DM answers everyone together {left ? `in ${left}s` : "now"}.
      </p>
      <div className="row">
        <button className="btn btn-small" onClick={onNow}>
          Don't wait
        </button>
        {mine && (
          <button className="btn btn-small" onClick={onTakeBack}>
            Take mine back
          </button>
        )}
      </div>
    </div>
  );
}
