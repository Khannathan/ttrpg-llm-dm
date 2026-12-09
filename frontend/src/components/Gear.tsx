// The pack (what you carry and wear) and the shop of the town you're in.
import { useEffect, useState } from "react";
import { api, type Character, type Item, type PlayState, type Shop } from "../api";

export function itemStats(i: Item): string {
  if (i.kind === "weapon") {
    const props = (i.props ?? []).map((p) => p.replace(/_/g, "-"));
    const bonus = i.bonus ? `, +${i.bonus} to hit and damage` : "";
    return `${i.damage} damage${bonus}${props.length ? ` · ${props.join(", ")}` : ""}`;
  }
  if (i.kind === "armor") {
    const dex = i.dex_cap === null || i.dex_cap === undefined ? " + DEX" : i.dex_cap ? ` + DEX (max ${i.dex_cap})` : "";
    return `AC ${(i.ac ?? 0) + i.bonus}${dex} · ${i.training} armor`;
  }
  if (i.kind === "shield") return `+${(i.ac ?? 0) + i.bonus} AC · needs ${i.training} training`;
  if (i.kind === "consumable") return `Heals ${i.heal} HP`;
  if (i.kind === "cape") return i.signature ? "Cape · its own cards and two passives" : "Cape · a card or two and a passive";
  if (i.kind === "ring" || i.kind === "amulet") return `${i.type_label} · a card and a passive`;
  if (i.kind === "scroll") return i.card ? `Teaches ${i.card.name}: ${i.card_text ?? ""}` : "A technique scroll";
  return i.type_label === i.name ? "" : i.type_label;
}

const WEARABLE = ["weapon", "armor", "shield", "cape", "ring", "amulet"];
const SLOT_ORDER = ["weapon", "offhand", "shield", "armor", "cape", "ring", "amulet"];
const slotOf = (i: Item) => (i.offhand ? "offhand" : i.kind);

const GROUPS: [string, (i: Item) => boolean][] = [
  ["Worn and wielded", (i) => i.equipped],
  ["Weapons, armor and trinkets", (i) => !i.equipped && WEARABLE.includes(i.kind)],
  ["Scrolls", (i) => i.kind === "scroll"],
  ["Potions", (i) => i.kind === "consumable"],
  ["Other things", (i) => i.kind === "gear"],
];

/** The level a piece of gear needs, shown when it's above 1. */
function LevelNeed({ item, heroLevel }: { item: Item; heroLevel?: number }) {
  const need = item.level ?? 1;
  if (need <= 1) return null;
  const short = heroLevel !== undefined && heroLevel < need;
  return (
    <span className={`item-level${short ? " too-high" : ""}`} title={short ? "You can't use this yet" : undefined}>
      {" "}
      · level {need}
    </span>
  );
}

function ItemLine({ item, heroLevel, children }: { item: Item; heroLevel?: number; children?: React.ReactNode }) {
  return (
    <li className={`item ${item.rarity}`}>
      <div className="item-main">
        <div className="item-name">
          {item.name}
          {item.qty > 1 && <span className="qty num"> × {item.qty}</span>}
          {item.offhand && <span className="muted small"> (off hand)</span>}
          {item.bound && (
            <span className="tag bound" title="Bound to you when you found it: it can't be traded">
              {" "}
              bound
            </span>
          )}
          {item.rarity !== "common" && <span className="rarity"> {item.rarity}</span>}
          <LevelNeed item={item} heroLevel={heroLevel} />
          {item.source === "favoured" && (
            <span className="tag favoured" title="Kept under the counter for people this town trusts">
              {" "}
              from the back room
            </span>
          )}
        </div>
        {itemStats(item) && <div className="item-stats num">{itemStats(item)}</div>}
        {item.description && <p className="item-desc">{item.description}</p>}
      </div>
      {children && <div className="item-actions">{children}</div>}
    </li>
  );
}

export function Pack({
  worldId,
  pc,
  inCombat,
  onState,
  onClose,
}: {
  worldId: string;
  pc: Character;
  inCombat: boolean;
  onState: (s: PlayState) => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<PlayState>) => {
    setBusy(true);
    setError(null);
    try {
      onState(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const inv = pc.inventory ?? [];

  return (
    <div className="gear-view">
      <header className="gear-head">
        <div>
          <h2>Your pack</h2>
          <p className="muted num">
            {pc.gold} gold · armor class {pc.armor_class}
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {inv.length === 0 && <p className="muted">You carry nothing but the clothes on your back.</p>}
      {GROUPS.map(([label, test]) => {
        const items = inv.filter(test);
        if (label === "Worn and wielded") items.sort((a, b) => SLOT_ORDER.indexOf(slotOf(a)) - SLOT_ORDER.indexOf(slotOf(b)));
        if (!items.length) return null;
        return (
          <section key={label}>
            <h3>{label}</h3>
            <ul className="item-list">
              {items.map((i) => (
                <ItemLine key={i.id} item={i} heroLevel={pc.level}>
                  {WEARABLE.includes(i.kind) && (
                    <button
                      className="btn"
                      disabled={busy || inCombat || (!i.equipped && pc.level < (i.level ?? 1))}
                      title={!i.equipped && pc.level < (i.level ?? 1) ? `Needs level ${i.level}` : undefined}
                      onClick={() => act(() => api.equip(worldId, i.id, !i.equipped))}
                    >
                      {i.equipped ? "Take off" : i.kind === "weapon" ? "Wield" : "Wear"}
                    </button>
                  )}
                  {!i.equipped && i.kind === "weapon" && (i.props ?? []).includes("light") && (
                    <button
                      className="btn btn-quiet"
                      disabled={busy || inCombat || pc.level < (i.level ?? 1)}
                      title="Carry it in your off hand, beside your main weapon (instead of a shield)"
                      onClick={() => act(() => api.equip(worldId, i.id, true, "offhand"))}
                    >
                      Off hand
                    </button>
                  )}
                  {i.kind === "scroll" && (
                    <button className="btn" disabled={busy || inCombat} onClick={() => act(() => api.learnScroll(worldId, i.id))}>
                      Learn
                    </button>
                  )}
                  {!i.equipped && (WEARABLE.includes(i.kind) || i.kind === "scroll") && (
                    <button
                      className="btn btn-quiet"
                      disabled={busy || inCombat}
                      title={`Break it down for ${Math.max(1, Math.round(i.price * 0.25))} gold`}
                      onClick={() => {
                        if (window.confirm(`Salvage ${i.name} for ${Math.max(1, Math.round(i.price * 0.25))} gold?`)) act(() => api.salvage(worldId, i.id, "gold"));
                      }}
                    >
                      Salvage
                    </button>
                  )}
                  {!i.equipped && WEARABLE.includes(i.kind) && (
                    <button
                      className="btn btn-quiet"
                      disabled={busy || inCombat}
                      title="Break it down into crafting materials"
                      onClick={() => {
                        if (window.confirm(`Break ${i.name} down into crafting materials?`)) act(() => api.salvage(worldId, i.id, "materials"));
                      }}
                    >
                      For materials
                    </button>
                  )}
                  {i.kind === "consumable" && (
                    <button
                      className="btn"
                      disabled={busy || pc.hp >= pc.max_hp}
                      title={pc.hp >= pc.max_hp ? "You're at full health" : undefined}
                      onClick={() => act(() => api.useItem(worldId, i.id))}
                    >
                      Drink
                    </button>
                  )}
                  {!i.equipped && (
                    <button
                      className="btn btn-quiet"
                      disabled={busy || inCombat}
                      onClick={() => {
                        if (window.confirm(`Leave ${i.name} behind? It's gone for good.`)) act(() => api.dropItem(worldId, i.id));
                      }}
                    >
                      Drop
                    </button>
                  )}
                </ItemLine>
              ))}
            </ul>
          </section>
        );
      })}
      {inCombat && <p className="muted small">You can drink a potion mid-fight, but changing gear has to wait.</p>}
    </div>
  );
}

export function ShopView({
  worldId,
  pc,
  onState,
  onClose,
}: {
  worldId: string;
  pc: Character;
  onState: (s: PlayState) => void;
  onClose: () => void;
}) {
  const [shop, setShop] = useState<Shop | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    api.shop(worldId).then(setShop).catch((e) => setError(e.message));
  }, [worldId]);

  const trade = async (action: "buy" | "sell", item: Item) => {
    setBusy(item.id);
    setError(null);
    try {
      const done = await api.trade(worldId, action, item.id, 1);
      setShop(done.shop);
      onState(done.state);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const haggle = async () => {
    setBusy("haggle");
    setError(null);
    try {
      const done = await api.haggle(worldId);
      setShop(done.shop);
      onState(done.state);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const specials = async () => {
    setBusy("specials");
    setError(null);
    try {
      setShop(await api.shopSpecials(worldId));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  if (!shop)
    return (
      <div className="gear-view">
        {error ? <div className="error">{error}</div> : <p className="muted">Finding the market…</p>}
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </div>
    );

  const sellable = (pc.inventory ?? []).filter((i) => !i.equipped);
  return (
    <div className="gear-view">
      <header className="gear-head">
        <div>
          <h2>{shop.name}</h2>
          <p className="muted">
            {shop.settlement}
            {shop.keeper ? `, kept by ${shop.keeper}` : ""}. You have <span className="num">{pc.gold}</span> gold.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {shop.terms && shop.terms.buy !== 1 && (
        <p className={`shop-terms ${shop.terms.buy < 1 ? "good" : "bad"}`}>
          {shop.terms.buy < 1
            ? `Today you pay ${Math.round((1 - shop.terms.buy) * 100)}% less and get more when you sell`
            : `Today you pay ${Math.round((shop.terms.buy - 1) * 100)}% more and get less when you sell`}
          {shop.terms.haggled
            ? `. The town is ${shop.terms.tier} toward you, and you ${(shop.terms.deal ?? 1) < 1 ? "talked the price down" : "soured the keeper by haggling"}.`
            : `: the town is ${shop.terms.tier} toward you.`}
        </p>
      )}
      {!!shop.terms?.conditions?.length && (
        <p className="shop-terms bad">
          {shop.settlement} is living through {shop.terms.conditions.join(", ")}
          {shop.terms.times && shop.terms.times !== 1
            ? `: prices are ${Math.round(Math.abs(shop.terms.times - 1) * 100)}% ${shop.terms.times > 1 ? "higher" : "lower"} for everyone.`
            : "."}
        </p>
      )}
      {!!shop.goods?.length && (
        <p className="shop-terms small">
          {shop.goods.map((g, i) => (
            <span key={g.good}>
              {i > 0 ? "; " : ""}
              <strong>{g.name}</strong>: {g.note} ({g.factor < 1 ? "-" : "+"}
              {Math.round(Math.abs(g.factor - 1) * 100)}%)
            </span>
          ))}
          .
        </p>
      )}
      <p className="haggle">
        <button
          className="btn"
          onClick={haggle}
          disabled={!!busy || !!shop.terms?.haggled}
          title={shop.terms?.haggled ? "You've haggled here today. Try again tomorrow." : undefined}
        >
          {busy === "haggle" ? "Haggling…" : shop.terms?.haggled ? "Haggled today" : "Haggle"}
        </button>
        <span className="muted small">
          {" "}
          A Persuasion check against DC 15. Win and prices drop for the day; lose and they rise a little.
        </span>
      </p>
      {shop.can_write_specials && (
        <p className="specials">
          <button className="btn" onClick={specials} disabled={!!busy}>
            {busy === "specials" ? "The keeper rummages in the back…" : "Ask about special wares"}
          </button>
          <span className="muted small"> Rare, storied pieces. New stock arrives every week.</span>
        </p>
      )}
      <div className="shop-cols">
        <section>
          <h3>For sale</h3>
          <ul className="item-list">
            {shop.items.map((i) => (
              <ItemLine key={i.id} item={i} heroLevel={pc.level}>
                <span className="price num">{i.price} gp</span>
                <button
                  className="btn"
                  disabled={!!busy || i.price > pc.gold}
                  title={i.price > pc.gold ? "Not enough gold" : undefined}
                  onClick={() => trade("buy", i)}
                >
                  Buy
                </button>
              </ItemLine>
            ))}
          </ul>
        </section>
        <section>
          <h3>Sell from your pack</h3>
          {sellable.length === 0 && <p className="muted small">Take off gear in your pack to sell it.</p>}
          <ul className="item-list">
            {sellable.map((i) => (
              <ItemLine key={i.id} item={i} heroLevel={pc.level}>
                {(shop.sell_prices[i.id] ?? Math.floor(i.price / 2)) > 0 ? (
                  <>
                    <span className="price num">{shop.sell_prices[i.id] ?? Math.floor(i.price / 2)} gp</span>
                    <button className="btn" disabled={!!busy} onClick={() => trade("sell", i)}>
                      Sell
                    </button>
                  </>
                ) : (
                  <span className="muted small">No one would pay for this</span>
                )}
              </ItemLine>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
