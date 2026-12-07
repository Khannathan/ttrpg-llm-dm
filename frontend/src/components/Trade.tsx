// Trading with another player's hero on your tile: each puts up items and gold, both
// accept, and the swap happens at once. Changing either side clears both acceptances.
import { useCallback, useEffect, useState } from "react";
import { api, listen, type Item, type Trade } from "../api";

/** The open trade for this hero, kept fresh as the other side changes it. */
export function useTrade(worldId: string, heroId: string | null) {
  const [trade, setTrade] = useState<Trade | null>(null);
  const refresh = useCallback(() => {
    if (!heroId) return;
    api
      .playerTrade(worldId)
      .then((r) => setTrade(r.trade))
      .catch(() => {});
  }, [worldId, heroId]);
  useEffect(() => {
    refresh();
    return listen(worldId, (e) => {
      if (e.kind === "trade" && heroId && e.heroes?.includes(heroId)) refresh();
    });
  }, [worldId, heroId, refresh]);
  return { trade, setTrade, refresh };
}

export function TradeWindow({
  worldId,
  trade,
  inventory,
  gold,
  onTrade,
  onDone,
}: {
  worldId: string;
  trade: Trade;
  inventory: Item[];
  gold: number;
  onTrade: (t: Trade | null) => void;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [coins, setCoins] = useState(String(trade.mine.gold));
  useEffect(() => setCoins(String(trade.mine.gold)), [trade.mine.gold]);

  const act = async (fn: () => Promise<{ trade: Trade | null; done?: boolean }>) => {
    setBusy(true);
    setError(null);
    try {
      const r = await fn();
      onTrade(r.trade);
      if (r.done) onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const offered = trade.mine.items;
  const putUp = (items: { id: string; qty: number }[], g = Number(coins) || 0) =>
    act(() => api.tradeOffer(worldId, trade.id, items, Math.max(0, g)));
  const spare = inventory.filter((i) => !i.equipped && !offered.some((o) => o.id === i.id));

  return (
    <section className="trade-window" aria-label={`Trading with ${trade.theirs.name}`}>
      <header className="training-top">
        <strong>Trading with {trade.theirs.name}</strong>
        <button className="btn btn-small" disabled={busy} onClick={() => act(() => api.tradeCancel(worldId, trade.id))}>
          Call it off
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      <div className="trade-sides">
        <div>
          <h4>You give {trade.mine.accepted && <span className="tag">accepted</span>}</h4>
          <ul className="item-list stacks">
            {offered.map((o) => (
              <li key={o.id}>
                <span>
                  {o.name} {o.qty > 1 && <span className="muted num">× {o.qty}</span>}
                </span>
                <button
                  className="btn btn-small"
                  disabled={busy}
                  onClick={() => putUp(offered.filter((x) => x.id !== o.id).map((x) => ({ id: x.id, qty: x.qty })))}
                >
                  Take back
                </button>
              </li>
            ))}
          </ul>
          <label className="small">
            Gold{" "}
            <input
              type="number"
              min={0}
              max={gold}
              value={coins}
              onChange={(e) => setCoins(e.target.value)}
              onBlur={() => Number(coins) !== trade.mine.gold && putUp(offered.map((x) => ({ id: x.id, qty: x.qty })))}
            />{" "}
            <span className="muted">of {gold}</span>
          </label>
          {spare.length > 0 && (
            <label className="small trade-add">
              Add{" "}
              <select
                value=""
                disabled={busy}
                onChange={(e) => {
                  const it = spare.find((i) => i.id === e.target.value);
                  if (it) putUp([...offered.map((x) => ({ id: x.id, qty: x.qty })), { id: it.id, qty: it.qty }]);
                }}
              >
                <option value="">an item from your pack…</option>
                {spare.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name}
                    {i.qty > 1 ? ` × ${i.qty}` : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <div>
          <h4>
            {trade.theirs.name} gives {trade.theirs.accepted && <span className="tag">accepted</span>}
          </h4>
          {trade.theirs.items.length === 0 && !trade.theirs.gold && <p className="muted small">Nothing yet.</p>}
          <ul className="item-list stacks">
            {trade.theirs.items.map((o) => (
              <li key={o.id}>
                <span>
                  {o.name} {o.qty > 1 && <span className="muted num">× {o.qty}</span>}{" "}
                  {o.stats && <span className="muted small">({o.stats})</span>}
                </span>
              </li>
            ))}
            {trade.theirs.gold > 0 && (
              <li>
                <span>{trade.theirs.gold} gold</span>
              </li>
            )}
          </ul>
        </div>
      </div>
      <p className="muted small">Changing either side clears both acceptances. Worn gear has to come off first.</p>
      <button className="btn btn-primary" disabled={busy || trade.mine.accepted} onClick={() => act(() => api.tradeAccept(worldId, trade.id))}>
        {trade.mine.accepted ? `Waiting for ${trade.theirs.name}…` : "Accept this trade"}
      </button>
    </section>
  );
}
