import { CreateWorld } from "./pages/CreateWorld";
import { Settings } from "./pages/Settings";
import { WorldList } from "./pages/WorldList";
import { WorldView } from "./pages/WorldView";
import { useRoute } from "./router";

export function App() {
  const route = useRoute();
  const [section, id, tab, sub] = route;

  let page;
  if (section === "new") page = <CreateWorld />;
  else if (section === "settings") page = <Settings />;
  else if (section === "world" && id)
    page = (
      <WorldView
        key={id}
        worldId={id}
        tab={tab === "map" || tab === "story" || tab === "codex" || tab === "characters" || tab === "edit" ? tab : "play"}
        sub={sub}
      />
    );
  else page = <WorldList />;

  return (
    <div className="shell">
      <header className="topbar">
        <a className="home" href="#/">
          TTRPG LLM DM
        </a>
        <nav aria-label="Main">
          <a className="tab" href="#/" aria-current={!section ? "page" : undefined}>
            Worlds
          </a>
          <a className="tab" href="#/new" aria-current={section === "new" ? "page" : undefined}>
            Create
          </a>
          <a className="tab" href="#/settings" aria-current={section === "settings" ? "page" : undefined}>
            Settings
          </a>
        </nav>
      </header>
      {page}
    </div>
  );
}
