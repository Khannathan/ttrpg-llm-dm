// Your name and password, and logging out.
import { useState, type FormEvent } from "react";
import { accounts } from "../api";
import { refreshAccount, setAccount, useMe } from "../account";
import { go } from "../router";

export function AccountPage() {
  const me = useMe();
  const account = me?.account;
  const [name, setName] = useState(account?.name ?? "");
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  if (!account) return <div className="page muted">Loading…</div>;
  const isHost = account.role === "host";

  const save = async (e: FormEvent, what: "name" | "password") => {
    e.preventDefault();
    setError(null);
    setSaved(null);
    try {
      const changes = what === "name" ? { name } : { password, current_password: current };
      setAccount(await accounts.edit(changes));
      setSaved(what === "name" ? "Name saved." : "Password saved. Other devices are signed out.");
      setCurrent("");
      setPassword("");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const logout = async () => {
    await accounts.logout().catch(() => {});
    await refreshAccount();
    go("/");
  };

  return (
    <div className="page">
      <div className="measure narrow">
        <h1>Your account</h1>
        <p className="lede">
          {isHost
            ? "You're the host: this computer runs the game. On this PC you never need to log in."
            : "You play on the host's computer. Your heroes stay in their worlds when you log out."}
        </p>
        <form className="form" onSubmit={(e) => save(e, "name")}>
          <div className="field">
            <label htmlFor="acct-name">Name</label>
            <input id="acct-name" type="text" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <button className="btn" type="submit" disabled={name.trim() === account.name}>
            Save name
          </button>
        </form>
        <form className="form section" onSubmit={(e) => save(e, "password")}>
          <h2>{account.has_password ? "Change password" : "Set a password"}</h2>
          {isHost && !account.has_password && (
            <p className="hint">Only needed if you want to play as the host from another computer, such as a laptop.</p>
          )}
          {account.has_password && (
            <div className="field">
              <label htmlFor="acct-current">Current password</label>
              <input
                id="acct-current"
                type="password"
                autoComplete="current-password"
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
                required
              />
            </div>
          )}
          <div className="field">
            <label htmlFor="acct-new">New password</label>
            <input
              id="acct-new"
              type="password"
              autoComplete="new-password"
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          <button className="btn" type="submit">
            Save password
          </button>
        </form>
        {error && <div className="error">{error}</div>}
        {saved && <p className="status-note">{saved}</p>}
        {!me.local && (
          <p className="section">
            <button className="btn btn-quiet" onClick={logout}>
              Log out
            </button>
          </p>
        )}
        {!isHost && (
          <p className="muted section">
            Got a code for another world? <a href="#/join">Join it here</a>.
          </p>
        )}
      </div>
    </div>
  );
}
