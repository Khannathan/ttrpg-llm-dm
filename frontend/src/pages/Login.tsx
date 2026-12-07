// Signing in from another computer, and joining a world with an invite code.
import { useEffect, useState, type FormEvent } from "react";
import { accounts } from "../api";
import { refreshAccount, setAccount } from "../account";
import { go } from "../router";

export function Login({ notice }: { notice?: string }) {
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWorking(true);
    setError(null);
    try {
      setAccount(await accounts.login(name, password));
      go("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="page">
      <div className="measure narrow">
        <h1>Log in</h1>
        <p className="lede">This game runs on a friend's computer. Log in with the name and password you chose when you joined.</p>
        {notice && <div className="notice">{notice}</div>}
        <form className="form" onSubmit={submit}>
          <div className="field">
            <label htmlFor="login-name">Name</label>
            <input id="login-name" type="text" autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          {error && <div className="error">{error}</div>}
          <button className="btn btn-primary" type="submit" disabled={working}>
            {working ? "Logging in…" : "Log in"}
          </button>
        </form>
        <p className="muted section">
          New here? Ask the host for an invite code, then <a href="#/join">join with your code</a>.
        </p>
      </div>
    </div>
  );
}

export function Join({ code: initial, signedIn }: { code?: string; signedIn: boolean }) {
  const [code, setCode] = useState(initial ?? "");
  const [world, setWorld] = useState<{ world_name: string; tagline: string } | null>(null);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);

  useEffect(() => {
    setWorld(null);
    if (code.replace(/[^A-Za-z0-9]/g, "").length !== 8) return;
    accounts
      .peekInvite(code)
      .then((w) => {
        setWorld(w);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }, [code]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWorking(true);
    setError(null);
    try {
      if (signedIn) {
        const { world_id } = await accounts.redeem(code);
        await refreshAccount();
        go(`/world/${world_id}/characters`);
      } else {
        const joined = await accounts.join(code, name, password);
        setAccount(joined);
        go(`/world/${joined.world_id}/characters`);
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="page">
      <div className="measure narrow">
        <h1>Join a world</h1>
        <p className="lede">
          {world ? (
            <>
              You're invited to <strong>{world.world_name}</strong>
              {world.tagline ? `: ${world.tagline}` : "."}
            </>
          ) : (
            "Enter the invite code the host gave you."
          )}
        </p>
        <form className="form" onSubmit={submit}>
          <div className="field">
            <label htmlFor="join-code">Invite code</label>
            <input
              id="join-code"
              type="text"
              autoComplete="off"
              value={code}
              onChange={(e) => setCode(e.target.value.toUpperCase())}
              placeholder="ABCD2345"
              required
            />
          </div>
          {!signedIn && (
            <>
              <div className="field">
                <label htmlFor="join-name">Your name</label>
                <input id="join-name" type="text" autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} required />
                <span className="hint">What the other players see. Already have an account here? Use your name and password.</span>
              </div>
              <div className="field">
                <label htmlFor="join-password">Password</label>
                <input
                  id="join-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <span className="hint">At least 6 characters. You'll use it to log in next time.</span>
              </div>
            </>
          )}
          {error && <div className="error">{error}</div>}
          <button className="btn btn-primary" type="submit" disabled={working}>
            {working ? "Joining…" : "Join"}
          </button>
        </form>
        {!signedIn && (
          <p className="muted section">
            Joined before? <a href="#/login">Log in</a>.
          </p>
        )}
      </div>
    </div>
  );
}
