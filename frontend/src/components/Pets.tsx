// Pets (see app/play/pets.py): tame the region's animals with a ration and a check, buy one
// from a town's pet seller, or find one on the fallen. One active pet fights beside you as a
// small ally, helps one kind of check and grows with you.
import { useEffect, useState } from "react";
import { api, type Pet, type PetsView, type PlayState } from "../api";

type Run = (label: string, fn: () => Promise<PlayState>) => Promise<boolean>;

function PetCard({ pet, busy, onAct }: { pet: Pet; busy: boolean; onAct: (action: "activate" | "rest" | "release" | "rename", name?: string) => void }) {
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState(false);
  return (
    <li className={`pet ${pet.rarity}${pet.active ? " active" : ""}`}>
      <div>
        <strong>{pet.name}</strong>
        {pet.name !== pet.species && <span className="muted"> the {pet.species}</span>}
        <span className="rarity"> {pet.rarity}</span>
        {pet.active && <span className="tag"> in the pet slot</span>}
      </div>
      <p className="muted small">
        Level {pet.level}
        {pet.xp_next ? ` (${pet.xp}/${pet.xp_next} XP)` : " (the highest)"} · {pet.knack_text}: +{pet.check_bonus} to {pet.skill} checks
        {pet.knack === "fetch" ? " · now and then brings something back after a fight" : ""}
      </p>
      {pet.description && <p className="small">{pet.description}</p>}
      <div className="begin-row">
        {pet.active ? (
          <button className="btn" disabled={busy} onClick={() => onAct("rest")}>
            Leave at rest
          </button>
        ) : (
          <button className="btn btn-primary" disabled={busy} onClick={() => onAct("activate")}>
            Put in the pet slot
          </button>
        )}
        {renaming ? (
          <>
            <input value={name} maxLength={30} onChange={(e) => setName(e.target.value)} placeholder="A name" aria-label="New name" />
            <button className="btn" disabled={busy || !name.trim()} onClick={() => (onAct("rename", name), setRenaming(false))}>
              Name
            </button>
          </>
        ) : (
          <button className="btn btn-quiet" disabled={busy} onClick={() => setRenaming(true)}>
            Rename
          </button>
        )}
        <button className="btn btn-quiet" disabled={busy} onClick={() => onAct("release")}>
          Let go
        </button>
      </div>
    </li>
  );
}

export function PetsPanel({
  worldId,
  busy,
  inFight,
  onRun,
  onClose,
}: {
  worldId: string;
  busy: string | null;
  inFight: boolean;
  onRun: Run;
  onClose: () => void;
}) {
  const [view, setView] = useState<PetsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = () =>
    api
      .pets(worldId)
      .then(setView)
      .catch((e) => setError((e as Error).message));
  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, busy]);
  const act = async (petId: string, action: "activate" | "rest" | "release" | "rename", name = "") => {
    try {
      setView(await api.petManage(worldId, petId, action, name));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const tame = async (animal: string) => {
    await onRun(`Tempting the ${animal}…`, () => api.petTame(worldId, animal));
    reload();
  };
  const buy = async (saleId: string) => {
    await onRun("Buying…", () => api.petBuy(worldId, saleId));
    reload();
  };
  const full = (view?.pets.length ?? 0) >= (view?.max_owned ?? 6);
  return (
    <div className="gear-view pets-view">
      <header className="gear-head">
        <div>
          <h2>Pets</h2>
          <p className="muted">
            Your active pet fights beside you as a small ally (it doesn't take a party spot), helps one kind of check, and
            grows with every fight. Keep up to {view?.max_owned ?? 6}.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Back to the story
        </button>
      </header>
      {error && <div className="error">{error}</div>}
      {!view && !error && <p className="muted">Whistling…</p>}
      {view && (
        <>
          <section>
            <h3>Your pets</h3>
            {view.pets.length ? (
              <ul className="pet-list">
                {view.pets.map((p) => (
                  <PetCard key={p.id} pet={p} busy={!!busy || inFight} onAct={(a, n) => act(p.id, a, n)} />
                ))}
              </ul>
            ) : (
              <p className="muted">No pets yet. Tame one of the animals here, or buy one in a town.</p>
            )}
          </section>
          <section>
            <h3>Animals here</h3>
            {view.wild.length ? (
              <ul className="pet-list">
                {view.wild.map((a) => (
                  <li key={a.name} className="pet">
                    <strong>{a.name}</strong> <span className="muted">· {a.temperament || "wild"} · {a.knack}</span>
                    {a.description && <p className="small">{a.description}</p>}
                    <button
                      className="btn"
                      disabled={!!busy || inFight || full || view.rations < view.tame_food}
                      title={view.rations < view.tame_food ? "You need a ration to tempt it" : undefined}
                      onClick={() => tame(a.name)}
                    >
                      Try to tame (a ration, Animal Handling DC {a.dc})
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No animals you could tame live in this region.</p>
            )}
          </section>
          {view.town && (
            <section>
              <h3>The pet seller in {view.town}</h3>
              {view.seller.length ? (
                <ul className="pet-list">
                  {view.seller.map((s) => (
                    <li key={s.id} className="pet">
                      <strong>{s.animal.name}</strong> <span className="muted">· {s.knack}</span>
                      <button className="btn" disabled={!!busy || inFight || full} onClick={() => buy(s.id)}>
                        Buy for {s.price} gold
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">Nothing for sale today.</p>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
