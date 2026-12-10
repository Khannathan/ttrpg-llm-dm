// Building (see app/play/building.py): found a village on open land or buy a plot in a town,
// build and upgrade from a fixed list over game days, run shops with a daily report.
import { useEffect, useState } from "react";
import { api, type BuildCost, type Building, type BuildingView, type Holding } from "../api";

function costText(c: BuildCost, labour: number | null) {
  const parts = [`${c.gold + (labour ?? 0) * c.workers} gold`];
  if (c.wood) parts.push(`${c.wood} wood`);
  if (c.metal) parts.push(`${c.metal} metal`);
  parts.push(labour === null ? `${c.workers} workers` : `${c.workers} labourers`);
  parts.push(`${c.days} day${c.days === 1 ? "" : "s"}`);
  return parts.join(", ");
}

function ShopBox({
  b,
  view,
  off,
  act,
}: {
  b: Building;
  view: BuildingView;
  off: boolean;
  act: (body: Parameters<typeof api.buildingAct>[1]) => void;
}) {
  const shop = b.shop!;
  const [markup, setMarkup] = useState(shop.markup);
  const [pick, setPick] = useState("");
  return (
    <div className="shop-box">
      <div className="squire-orders">
        <label>
          Prices at{" "}
          <input type="number" min={50} max={200} step={5} value={Math.round(markup * 100)} onChange={(e) => setMarkup(Number(e.target.value) / 100)} />% of
          worth
        </label>
        <button className="btn btn-small" disabled={off || markup === shop.markup} onClick={() => act({ action: "price", building_id: b.id, markup })}>
          Set
        </button>
      </div>
      <p className="small">
        On the shelves:{" "}
        {shop.stock.length
          ? shop.stock.map((i) => (
              <span key={i.id} className="stock-lot">
                {i.name}
                {i.qty > 1 ? ` ×${i.qty}` : ""}{" "}
                <button className="btn btn-small" disabled={off} onClick={() => act({ action: "unstock", building_id: b.id, item_id: i.id })}>
                  Take back
                </button>
              </span>
            ))
          : "nothing yet."}
      </p>
      <div className="squire-orders">
        <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Item to stock">
          <option value="">Stock an item from your pack…</option>
          {view.pack.map((i) => (
            <option key={i.id} value={i.id}>
              {i.name}
              {i.qty > 1 ? ` ×${i.qty}` : ""} ({i.price} gold)
            </option>
          ))}
        </select>
        <button className="btn btn-small" disabled={off || !pick} onClick={() => act({ action: "stock", building_id: b.id, item_id: pick })}>
          Stock
        </button>
      </div>
      {shop.report.length > 0 && (
        <details>
          <summary>
            Sales report: {shop.report[0].gold} gold on day {shop.report[0].day}
          </summary>
          <ul className="small">
            {shop.report.map((r) => (
              <li key={r.day}>
                Day {r.day}: {r.gold} gold{r.sold.length ? ` (${r.sold.map((s) => `${s.qty} ${s.name}`).join(", ")})` : ", nothing sold"}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function HoldingCard({ h, view, off, act }: { h: Holding; view: BuildingView; off: boolean; act: (body: Parameters<typeof api.buildingAct>[1]) => void }) {
  const labour = view.workers_free === null ? view.labour_gold : null;
  const room = h.buildings.length < h.cap;
  return (
    <li className="renown-region">
      <strong>{h.name}</strong>{" "}
      <span className="muted">
        · {{ village: "your village", city: "the guild's city", plot: "your plot" }[h.kind]} · {h.kind === "city" ? h.buildings.length : `${h.buildings.length}/${h.cap}`} buildings
        {h.defence ? ` · defence ${h.defence}` : ""}
        {h.here ? " · you are here" : ""}
      </span>
      <ul className="renown-buffs">
        {h.buildings.map((b) => (
          <li key={b.id} className="building-row">
            <div>
              {b.name} <span className="muted">level {b.level}/{b.max}</span>
              {b.text && <span className="muted small"> · {b.text}</span>}
              {b.work && <span className="small"> · building level {b.work.to}, {b.work.days_left} day(s) left</span>}
              {h.here && b.type === "shop" && b.level > 0 && b.shop && <ShopBox b={b} view={view} off={off} act={act} />}
            </div>
            {h.here && b.next && !b.work && (
              <button
                className="btn btn-small"
                disabled={off}
                title={`${costText(b.next, labour)}. ${b.next_text}`}
                onClick={() => act({ action: "upgrade", kind: b.type, building_id: b.id })}
              >
                Upgrade
              </button>
            )}
          </li>
        ))}
      </ul>
      {Object.keys(h.store).length > 0 && (
        <p className="small">
          In store: {Object.entries(h.store).map(([k, v]) => `${v} ${k}`).join(", ")} (room for {h.store_room}){" "}
          {h.here && (
            <button className="btn btn-small" disabled={off} onClick={() => act({ action: "collect" })}>
              Take
            </button>
          )}
        </p>
      )}
      {h.here && room && (
        <div className="build-new">
          <h4>Build</h4>
          <ul>
            {view.types
              .filter((t) => (h.kind === "plot" ? t.plot : !t.city || h.kind === "city"))
              .map((t) => (
                <li key={t.id}>
                  <button className="btn btn-small" disabled={off} onClick={() => act({ action: "build", kind: t.id })}>
                    {t.label}
                  </button>{" "}
                  <span className="muted small">
                    {t.text} {costText(t.first, labour)}
                  </span>
                </li>
              ))}
          </ul>
        </div>
      )}
    </li>
  );
}

export function BuildingPanel({ worldId, busy, inFight, onClose }: { worldId: string; busy: string | null; inFight: boolean; onClose: () => void }) {
  const [view, setView] = useState<BuildingView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  useEffect(() => {
    api
      .building(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  }, [worldId, busy]);
  const act = async (body: Parameters<typeof api.buildingAct>[1]) => {
    setError(null);
    try {
      setView(await api.buildingAct(worldId, body));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const off = !!busy || inFight;
  const ownsHere = view?.holdings.some((h) => h.here);
  return (
    <div className="gear-view building-view">
      <header className="gear-head">
        <div>
          <h2>Building</h2>
          <p className="muted">
            Found a village on open land or buy a plot in a town, then build. Work takes game days and uses gold, wood and
            metal from your pack{view?.workers_free === null ? " and hired labourers" : " and your people on the building job"}.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Surveying…</p>}
      {view && (
        <>
          <p className="small muted">
            In your pack: {view.wood} wood, {view.metal} metal
            {view.workers_free !== null ? ` · ${view.workers_free} builders free` : ""}
            {view.staff_needed ? ` · staff ${Math.round(view.staffing * 100)}% of the ${view.staff_needed} needed` : ""}
          </p>
          {view.holdings.length > 0 && (
            <section>
              <h3>Your holdings</h3>
              <ul className="renown-list">
                {view.holdings.map((h) => (
                  <HoldingCard key={h.id} h={h} view={view} off={off} act={act} />
                ))}
              </ul>
            </section>
          )}
          <section>
            <h3>New land</h3>
            {view.town && !ownsHere && (
              <button className="btn" disabled={off} onClick={() => act({ action: "plot" })}>
                Buy a plot in {view.town} ({view.plot_price} gold)
              </button>
            )}
            {!view.town && !view.here && (
              view.site ? (
                <p className="muted">{view.site}.</p>
              ) : (
                <div className="squire-orders">
                  <input value={name} maxLength={40} placeholder="Name your village" onChange={(e) => setName(e.target.value)} />
                  <button className="btn" disabled={off || name.trim().length < 2} onClick={() => act({ action: "found", name })}>
                    Found a village here ({view.found_cost} gold{view.ruler ? `; ${view.ruler} rules here and takes a tax` : ""})
                  </button>
                </div>
              )
            )}
          </section>
        </>
      )}
    </div>
  );
}
