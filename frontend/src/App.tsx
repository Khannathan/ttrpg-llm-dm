import { useMe } from "./account";
import { AccountPage } from "./pages/Account";
import { CreateWorld } from "./pages/CreateWorld";
import { Join, Login } from "./pages/Login";
import { Settings } from "./pages/Settings";
import { WorldList } from "./pages/WorldList";
import { WorldView } from "./pages/WorldView";
import { useRoute } from "./router";

const WORLD_TABS = ["map", "story", "codex", "characters", "edit", "players"] as const;

export function App() {
  const route = useRoute();
  const [section, id, tab, sub] = route;
  const me = useMe();
  const account = me?.account ?? null;
  const isHost = account?.role === "host";

  let page;
  if (me === undefined) page = <div className="page muted">Loading…</div>;
  else if (section === "join") page = <Join code={id} signedIn={!!account} />;
  else if (!account) page = <Login />;
  else if (section === "new" && isHost) page = <CreateWorld />;
  else if (section === "rebuild" && id && isHost) page = <CreateWorld key={id} rebuildFrom={id} />;
  else if (section === "settings" && isHost) page = <Settings />;
  else if (section === "account") page = <AccountPage />;
  else if (section === "world" && id) {
    const t = (WORLD_TABS as readonly string[]).includes(tab ?? "") ? (tab as (typeof WORLD_TABS)[number]) : tab === "play" ? "play" : "map";
    page = <WorldView key={id} worldId={id} tab={(t === "edit" || t === "players") && !isHost ? "play" : t} sub={sub} />;
  } else page = <WorldList />;

  const online = me?.server.online ?? [];

  return (
    <div className="shell">
      <header className="topbar">
        <a className="home" href="#/">
          TTRPG LLM DM
        </a>
        <nav aria-label="Main">
          {account && (
            <a className="tab" href="#/" aria-current={!section ? "page" : undefined}>
              Worlds
            </a>
          )}
          {isHost && (
            <a className="tab" href="#/new" aria-current={section === "new" ? "page" : undefined}>
              Create
            </a>
          )}
          {isHost && (
            <a className="tab" href="#/settings" aria-current={section === "settings" ? "page" : undefined}>
              Settings
            </a>
          )}
        </nav>
        {account && (
          <span className="who">
            {online.length > 1 && (
              <span className="muted" title={online.map((o) => o.name).join(", ")}>
                {online.length} online ·{" "}
              </span>
            )}
            <a className="tab" href="#/account" aria-current={section === "account" ? "page" : undefined}>
              {account.name}
            </a>
          </span>
        )}
      </header>
      {page}
    </div>
  );
}
