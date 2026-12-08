// The game itself: the story log, what you say to the DM, rolls, fights and rest.
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { api, listen, type WorldClock, type Character, type CombatActionKind, type CombatState, type CompanionOrder, type Difficulty, type Item, type Leveling, type PlayMessage, type PlayState, type Quest, type SaveSlot, type Title, type Wanted } from "../api";
import { Paragraphs } from "../md";
import { CompanionCard, Recruit } from "./Companion";
import { Pack, ShopView } from "./Gear";
import { LevelUpView } from "./LevelUp";
import { SubclassView } from "./Subclass";
import { AbilitiesView, ResourceLine } from "./Powers";
import { SavesView } from "./Saves";
import { QuestCard, QuestLog } from "./Quests";
import { StandingView } from "./Standing";
import { SkillsPanel } from "./Skills";
import { AwayReport, GrindBar, GrindPanel } from "./Grind";
import { NewsView } from "./News";
import { CardBattle } from "./CardBattle";
import { DeckBuilder } from "./DeckBuilder";
import { useIsHost, useMe } from "../account";
import { GatheringBar, PartyPanel, usePartyRoster } from "./Party";
import { TradeWindow, useTrade } from "./Trade";

function signed(n: number) {
  return n >= 0 ? `+${n}` : `${n}`;
}

/** Hurt, or short of something a rest restores (``short``: only what a short rest restores). */
function worse(c: Character, short = false): boolean {
  const r = c.resources;
  if (c.hp < c.max_hp || (r?.pool && r.pool.points < r.pool.max)) return true;
  if (short || !r) return false;
  if (r.points_max !== undefined && (r.points ?? 0) < r.points_max) return true;
  if (r.slots_max && Object.entries(r.slots_max).some(([t, n]) => (r.slots?.[t] ?? 0) < n)) return true;
  return !!r.uses && Object.values(r.uses).some((n) => n < 1);
}

export function Play({ worldId }: { worldId: string }) {
  const [state, setState] = useState<PlayState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // what we're waiting on
  const [pendingText, setPendingText] = useState<string | null>(null);
  const [beginAgain, setBeginAgain] = useState(false);
  const [choosing, setChoosing] = useState(false); // picking which of your heroes to play
  const [panel, setPanel] = useState<"story" | "pack" | "shop" | "recruit" | "standing" | "saves" | "level" | "abilities" | "quests" | "news" | "subclass" | "skills" | "deck" | "grind">("story");
  const [autos, setAutos] = useState<SaveSlot[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [live, setLive] = useState<string>(""); // the DM's narration as it's written
  const [settled, setSettled] = useState<PlayMessage[]>([]); // rolls and blows already decided
  const [warming, setWarming] = useState<string | null>(null);
  const [recap, setRecap] = useState(true); // shown when you come back, until you act
  const [freshAfter, setFreshAfter] = useState<number>(Infinity); // messages newer than this animate
  const isHost = useIsHost();
  const myId = useMe()?.account?.id;
  // Another player's turn with the DM: who, and the narration as it arrives.
  const [others, setOthers] = useState<{ who: string; text: string; waiting: number } | null>(null);
  const [gathering, setGathering] = useState<PlayState["gathering"]>(null);
  const roster = usePartyRoster(worldId, state?.adventure ?? null);
  const trading = useTrade(worldId, state?.character?.id ?? null);
  useEffect(() => setGathering(roster.roster?.gathering ?? null), [roster.roster]);
  const busyRef = useRef<string | null>(null);
  busyRef.current = busy;
  const refreshSaves = () =>
    !isHost
      ? Promise.resolve()
      : api
          .saves(worldId)
          .then((l) => setAutos(l.filter((x) => x.kind === "auto")))
          .catch(() => {});

  useEffect(() => {
    api
      .play(worldId)
      .then((s) => {
        setState(s);
        setFreshAfter(s.messages.length ? s.messages[s.messages.length - 1].id : 0);
      })
      .catch((e) => setError(e.message));
    refreshSaves();
    // Load the DM model now, so the first turn doesn't wait for it. Only say so if it's slow.
    let done = false;
    const slow = window.setTimeout(() => !done && setWarming("Loading the DM model in LM Studio…"), 700);
    api
      .warm("dm")
      .then((r) => setWarming(r.status === "error" ? `The DM model didn't load: ${r.error}` : null))
      .catch(() => setWarming(null))
      .finally(() => {
        done = true;
        window.clearTimeout(slow);
      });
    return () => window.clearTimeout(slow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId]);

  // Other players share the DM. While it answers one of them, say so (their story stays
  // theirs: only show the words if it's this hero's own adventure), and reload when
  // someone changes this adventure or the heroes in it.
  const heroRef = useRef<string | null>(null);
  heroRef.current = state?.adventure ?? state?.character?.id ?? null;
  const fightingRef = useRef(false); // a picture finished drawing: worth a reload mid-fight
  fightingRef.current = !!state?.combat;
  useEffect(() => {
    return listen(worldId, (e) => {
      const mine = busyRef.current !== null;
      const same = !!e.hero && e.hero === heroRef.current;
      if (e.kind === "busy" && !mine) setOthers({ who: e.who ?? "Someone", text: "", waiting: e.waiting ?? 0 });
      else if (e.kind === "live" && !mine)
        setOthers((o) => ({ who: e.who ?? o?.who ?? "Someone", text: same ? e.text ?? "" : "", waiting: o?.waiting ?? 0 }));
      else if (e.kind === "idle") setOthers(null);
      else if (e.kind === "kicked" && e.account === myId) window.location.reload();
      else if (e.kind === "rewound" && e.by !== myId) {
        setNotice(`The host turned the world back ${e.minutes ?? "a few"} minutes.`);
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
      }
      else if (e.kind === "gather" && same) setGathering(e.gathering ?? null);
      else if (e.kind === "clock" && e.clock) {
        const c = e.clock;
        // A new day can bring news and a fresh long rest: reload; otherwise just move the hands.
        if (e.new_day && !mine)
          api
            .play(worldId)
            .then(setState)
            .catch(() => {});
        else setState((s) => (s ? { ...s, clock: c } : s));
      }
      else if (e.kind === "art" && !mine && fightingRef.current)
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
      else if (e.kind === "changed" && e.by !== myId && !mine && (same || e.area === "characters"))
        api
          .play(worldId)
          .then(setState)
          .catch(() => {});
    });
  }, [worldId, myId]);

  // Coming back to the story from another panel shouldn't replay old dice.
  useEffect(() => {
    if (panel !== "story" && state?.messages.length) setFreshAfter(state.messages[state.messages.length - 1].id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [panel]);

  // While the DM writes, show the narration as it arrives.
  useEffect(() => {
    if (!busy) {
      setLive("");
      setSettled([]);
      return;
    }
    let stop = false;
    const last = state?.messages.length ? state.messages[state.messages.length - 1].id : 0;
    const tick = async () => {
      while (!stop) {
        try {
          const r = await api.live(worldId, last);
          if (!stop) {
            const done = r.messages.filter((m) => m.kind !== "player");
            setSettled(done);
            // Once the narration is saved as a message, stop showing the draft of it.
            setLive(done.some((m) => m.kind === "dm") ? "" : r.text);
          }
        } catch {
          /* the next tick will try again */
        }
        await new Promise((ok) => window.setTimeout(ok, 300));
      }
    };
    tick();
    return () => {
      stop = true;
    };
  }, [busy, worldId]);

  const loaded = (s: PlayState, slot: SaveSlot) => {
    setState(s);
    setPanel("story");
    setNotice(
      `${slot.kind === "auto" ? "Rewound" : `Loaded “${slot.name}”`}. Changed your mind? The game you left is at the top of the rewind list in Saves.`,
    );
    refreshSaves();
  };
  const rewind = async (slot: SaveSlot) => {
    setBusy("Rewinding…");
    setError(null);
    try {
      const done = await api.loadSave(worldId, slot.id);
      loaded(done.state, done.loaded);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const run = async (label: string, fn: () => Promise<PlayState>, said?: string) => {
    setBusy(label);
    setError(null);
    setPendingText(said ?? null);
    setNotice(null);
    setRecap(false);
    try {
      const next = await fn();
      setState(next);
      if ("gathering" in next) setGathering(next.gathering ?? null);
      else setGathering(null);
      refreshSaves();
      roster.refresh();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(null);
      setPendingText(null);
    }
  };

  const questAct = (q: Quest, action: "accept" | "decline" | "abandon") =>
    run(action === "accept" ? "Taking it on…" : action === "decline" ? "Declining…" : "Abandoning…", () => api.questAction(worldId, q.id, action));

  if (!state) return error ? <div className="page error">{error}</div> : <div className="page muted">Opening the adventure…</div>;
  if (!state.active || !state.play || !state.character || beginAgain || choosing) {
    return (
      <Begin
        worldId={worldId}
        currentId={state.active ? state.character?.id ?? null : null}
        restart={beginAgain}
        busy={!!busy}
        onCancel={state.active && state.play && state.character ? () => (setBeginAgain(false), setChoosing(false)) : undefined}
        onStart={async (id, difficulty, permadeath, restart) => {
          if (await run("Setting the scene…", () => api.startPlay(worldId, id, restart, difficulty, permadeath))) {
            setBeginAgain(false);
            setChoosing(false);
          }
        }}
        onContinue={async (id) => {
          if (await run("Picking up the story…", () => api.switchHero(worldId, id))) {
            setBeginAgain(false);
            setChoosing(false);
          }
        }}
        error={error}
      />
    );
  }
  const over = !!state.play.over;
  const party = [state.character, ...state.companions];
  const worn = party.some((c) => worse(c));
  const shortLeft = state.short_rests_left ?? 2;
  const shortRestWhy = !shortLeft
    ? { ok: false, text: "Two short rests a day; more when a new day comes (every real hour)" }
    : !party.some((c) => worse(c, true))
      ? { ok: false, text: "Nobody needs a breather" }
      : { ok: true, text: `An hour's breather: heal a little and refill technique pools (${shortLeft} left today)` };
  const quests = state.quests ?? [];
  const underWay = quests.filter((q) => q.status === "active").length;
  const offerWaiting = quests.some((q) => q.status === "offered");

  return (
    <div className="play-layout">
      <section className="play-main" aria-label={{ story: "Story", pack: "Pack", shop: "Shop", recruit: "Find a companion", standing: "Standing", saves: "Saves", level: "Level up", abilities: "Spells and abilities", quests: "Quests", news: "News", subclass: "Subclass", skills: "Skills", deck: "Your deck", grind: "Grind spots" }[panel]}>
        {trading.trade && (
          <TradeWindow
            worldId={worldId}
            trade={trading.trade}
            inventory={state.character.inventory ?? []}
            gold={state.character.gold ?? 0}
            onTrade={trading.setTrade}
            onDone={() =>
              api
                .play(worldId)
                .then(setState)
                .catch(() => {})
            }
          />
        )}
        {panel === "saves" && (
          <div className="story-log">
            <SavesView worldId={worldId} onLoaded={loaded} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "abilities" && (
          <div className="story-log">
            <AbilitiesView worldId={worldId} state={state} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "level" && (
          <div className="story-log">
            <LevelUpView worldId={worldId} pc={state.character} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "subclass" && (
          <div className="story-log">
            <SubclassView worldId={worldId} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "pack" && (
          <div className="story-log">
            <Pack
              worldId={worldId}
              pc={state.character}
              inCombat={state.play.mode === "combat"}
              onState={setState}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "shop" && (
          <div className="story-log">
            <ShopView worldId={worldId} pc={state.character} onState={setState} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "quests" && (
          <div className="story-log">
            <QuestLog
              worldId={worldId}
              quests={state.quests ?? []}
              busy={!!busy}
              onAct={questAct}
              onPin={(q, placeId) => run("Moving the marker…", () => api.questMarker(worldId, q.id, placeId))}
              onTakeJob={(j) => run("Taking the job…", () => api.takeJob(worldId, j.id))}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "deck" && (
          <div className="story-log">
            <DeckBuilder worldId={worldId} onClose={() => setPanel("story")} onChanged={() => api.play(worldId).then(setState).catch(() => undefined)} />
          </div>
        )}
        {panel === "grind" && (
          <div className="story-log">
            <GrindPanel
              worldId={worldId}
              busy={busy}
              inFight={!!state.combat}
              onRun={run}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "skills" && (
          <div className="story-log">
            <SkillsPanel worldId={worldId} heroId={state.character.id} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "standing" && (
          <div className="story-log">
            <StandingView
              worldId={worldId}
              gold={state.character?.gold ?? 0}
              onState={setState}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "news" && (
          <div className="story-log">
            {error && <div className="error">{error}</div>}
            <NewsView
              worldId={worldId}
              inTown={!!state.character.location?.settlement_id && !state.combat && !over}
              busy={!!busy}
              refresh={state.clock.day}
              onPassTime={(days) => run("Passing time…", () => api.passTime(worldId, days))}
              onClose={() => setPanel("story")}
            />
          </div>
        )}
        {panel === "recruit" && (
          <div className="story-log">
            <Recruit worldId={worldId} state={state} busy={busy} onRun={run} onClose={() => setPanel("story")} />
          </div>
        )}
        {panel === "story" && (
          <>
            <StoryLog
              messages={busy ? [...state.messages, ...settled.filter((m) => m.id > (state.messages.at(-1)?.id ?? 0))] : state.messages}
              character={state.character}
              pendingText={pendingText}
              busy={busy}
              notice={notice ?? warming}
              live={live}
              freshAfter={freshAfter}
              recap={recap && state.messages.length > 1 ? recapText(state) : null}
              quests={quests}
              onQuest={busy || over ? undefined : questAct}
              day={state.clock.day}
              autos={autos}
              onRewind={busy || !isHost ? undefined : rewind}
            />
            {others && !busy && (
              <div className="notice others-turn" aria-live="polite">
                <strong>The DM is answering {others.who}…</strong>
                {!others.text && <span className="muted"> Anything you do now waits its turn.</span>}
                {others.text && <Paragraphs text={others.text} />}
                {others.waiting > 0 && <span className="muted"> {others.waiting} more waiting.</span>}
              </div>
            )}
            {gathering && !busy && (
              <GatheringBar
                g={gathering}
                me={state.character.id}
                onNow={() => run("The DM is writing…", () => api.actNow(worldId))}
                onTakeBack={() => run("Taking it back…", () => api.takeBack(worldId))}
              />
            )}
            {!over && state.combat && "kind" in state.combat && (
              <CardBattle
                fight={state.combat}
                busy={!!busy}
                onMove={(move, opts) => run(move === "end" ? "The foes move…" : "Playing…", () => api.cardMove(worldId, move, opts))}
                onOrder={(ally, order, target) => run("Giving orders…", () => api.combatOrder(worldId, ally, order, target))}
              />
            )}
            {state.play?.away?.status === "done" && (
              <AwayReport run={state.play.away} busy={busy} onSeen={() => run("…", () => api.awaySeen(worldId))} />
            )}
            {state.play?.away?.status === "active" && (
              <p className="notice">
                {state.play.away.began
                  ? `The party is grinding at ${state.play.away.name}.`
                  : `The party will grind at ${state.play.away.name} once you've gone.`}{" "}
                <button className="btn btn-small" disabled={!!busy} onClick={() => run("Calling the party back…", () => api.awayStop(worldId))}>
                  Call them back
                </button>
              </p>
            )}
            {!over && !state.combat && state.play?.grind && (
              <GrindBar worldId={worldId} grind={state.play.grind} busy={busy} onRun={run} onOpen={() => setPanel("grind")} />
            )}
            {over ? (
              <StoryOver name={state.character.name} onRewind={isHost ? () => setPanel("saves") : undefined} onBegin={() => setChoosing(true)} />
            ) : (
              <Composer
                state={state}
                busy={busy}
                error={error}
                onSay={(text) => run("The DM is writing…", () => api.act(worldId, text), text)}
                onChat={
                  state.players?.length
                    ? async (text) => {
                        try {
                          const { message } = await api.chat(worldId, text);
                          setState((s) => (s ? { ...s, messages: [...s.messages, message] } : s));
                          return true;
                        } catch (e) {
                          setError((e as Error).message);
                          return false;
                        }
                      }
                    : undefined
                }
                onRoll={() => run("Rolling…", () => api.rollCheck(worldId))}
              />
            )}
          </>
        )}
      </section>
      <aside className="sidebar play-side">
        <CharacterPanel
          worldId={worldId}
          pc={state.character}
          day={state.clock.day}
          clock={state.clock}
          leveling={state.leveling}
          titles={state.titles ?? []}
          wanted={state.wanted ?? []}
        />
        <p className="muted small play-mode">{modeLine(state.play.difficulty, state.play.permadeath)}</p>
        <LootShares state={state} worldId={worldId} onState={setState} />
        <PartyPanel
          worldId={worldId}
          roster={roster.roster}
          busy={!!busy || !!state.combat}
          onState={(s) => {
            setState(s);
            setGathering(null);
            roster.refresh();
          }}
          onRoster={roster.set}
          onError={setError}
          onTrade={(heroId) =>
            api
              .tradeWith(worldId, heroId)
              .then((r) => trading.setTrade(r.trade))
              .catch((e) => setError(e.message))
          }
        />
        {!!state.leveling?.pending && !state.combat && !over && (
          <button
            className="btn btn-primary level-cta"
            aria-pressed={panel === "level"}
            onClick={() => setPanel(panel === "level" ? "story" : "level")}
          >
            Level up to {state.leveling.level + 1}
          </button>
        )}
        {!!state.leveling?.subclass_due && !state.leveling.pending && !state.combat && !over && (
          <button
            className="btn btn-primary level-cta"
            aria-pressed={panel === "subclass"}
            onClick={() => setPanel(panel === "subclass" ? "story" : "subclass")}
          >
            Choose your subclass
          </button>
        )}
        <div className="side-actions">
          {!!state.character.powers?.length && !state.combat && !over && (
            <button className="btn" aria-pressed={panel === "abilities"} onClick={() => setPanel(panel === "abilities" ? "story" : "abilities")}>
              Spells and abilities
            </button>
          )}
          <button className="btn" aria-pressed={panel === "pack"} onClick={() => setPanel(panel === "pack" ? "story" : "pack")}>
            Your pack ({(state.character.inventory ?? []).length})
          </button>
          <button className="btn" aria-pressed={panel === "skills"} onClick={() => setPanel(panel === "skills" ? "story" : "skills")}>
            Skills
          </button>
          {state.combat_style === "cards" && !state.combat && !over && (
            <button className="btn" aria-pressed={panel === "deck"} onClick={() => setPanel(panel === "deck" ? "story" : "deck")}>
              Your deck
            </button>
          )}
          {state.combat_style === "cards" && !over && (
            <button className="btn" aria-pressed={panel === "grind"} onClick={() => setPanel(panel === "grind" ? "story" : "grind")}>
              Grind spots
            </button>
          )}
          {(quests.length > 0 || !over) && (
            <button
              className={`btn${offerWaiting ? " btn-attention" : ""}`}
              aria-pressed={panel === "quests"}
              onClick={() => setPanel(panel === "quests" ? "story" : "quests")}
            >
              {`Quests${underWay ? ` (${underWay} under way)` : ""}${offerWaiting ? ", an offer waits" : ""}`}
            </button>
          )}
          {isHost && (
            <button className="btn" aria-pressed={panel === "saves"} onClick={() => setPanel(panel === "saves" ? "story" : "saves")}>
              Saves and rewind
            </button>
          )}
          <button className="btn" aria-pressed={panel === "standing"} onClick={() => setPanel(panel === "standing" ? "story" : "standing")}>
            Your standing
          </button>
          <button className="btn" disabled={!!busy || state.play.mode === "combat"} onClick={() => setChoosing(true)}>
            Play another hero
          </button>
          <button className="btn" aria-pressed={panel === "news"} onClick={() => setPanel(panel === "news" ? "story" : "news")}>
            {state.character.location?.settlement_id ? "News and pass time" : "News of the world"}
          </button>
          {state.character.location?.settlement_id && !state.combat && !over && (
            <button className="btn" aria-pressed={panel === "shop"} onClick={() => setPanel(panel === "shop" ? "story" : "shop")}>
              Visit the shop
            </button>
          )}
          {state.character.location?.settlement_id && !state.combat && !over && (roster.roster?.room ?? 4 - state.companions.length - 1) > 0 && (
            <button className="btn" aria-pressed={panel === "recruit"} onClick={() => setPanel(panel === "recruit" ? "story" : "recruit")}>
              {state.candidate ? `Talk to ${state.candidate.name}` : "Look for a companion"}
            </button>
          )}
        </div>
        {over ? null : state.combat && "kind" in state.combat ? (
          <p className="muted small">A card fight is on: your hand is under the story.</p>
        ) : state.combat ? (
          <CombatPanel
            fight={state.combat}
            heroId={state.character.id}
            busy={!!busy}
            potion={(state.character.inventory ?? []).find((i) => i.kind === "consumable") ?? null}
            onAction={(action, target, ability) => run("Resolving…", () => api.combatAction(worldId, action, target, ability))}
            onOrder={(ally, order, target) => run("Giving orders…", () => api.combatOrder(worldId, ally, order, target))}
            onPotion={(id) => run("Drinking…", () => api.useItem(worldId, id))}
          />
        ) : (
          <div className="side-actions">
            <a className="btn" href={`#/world/${worldId}/map`}>
              Travel on the map
            </a>
            <button
              className="btn"
              disabled={!!busy || !shortRestWhy.ok}
              onClick={() => run("Resting…", () => api.shortRest(worldId))}
              title={shortRestWhy.text}
            >
              Take a short rest
            </button>
            <button
              className="btn"
              disabled={!!busy || !worn || state.long_rest_ready === false}
              onClick={() => run("Resting…", () => api.rest(worldId))}
              title={
                state.long_rest_ready === false
                  ? "One long rest a day. A new day comes every hour of real time."
                  : worn
                    ? "Sleep: full HP, spells and pools"
                    : "You're already rested"
              }
            >
              Take a long rest
            </button>
          </div>
        )}
        {state.companions.map((c) => (
          <CompanionCard
            key={c.id}
            worldId={worldId}
            c={c}
            others={state.companions.filter((o) => o.id !== c.id)}
            canPart={!state.combat && !busy}
            onState={setState}
          />
        ))}
      </aside>
    </div>
  );
}

// ---- before the adventure -----------------------------------------------------

const DIFFICULTIES: { key: Difficulty; name: string; text: string }[] = [
  { key: "story", name: "Story", text: "Smaller fights. For when you're here for the tale." },
  { key: "normal", name: "Normal", text: "Fights a lone hero usually wins, and bosses that can kill." },
  { key: "hard", name: "Hard", text: "More foes and tougher ones. Plan, retreat, rest." },
];

function modeLine(difficulty: Difficulty | undefined, permadeath: boolean | undefined) {
  const name = DIFFICULTIES.find((d) => d.key === (difficulty ?? "normal"))?.name ?? "Normal";
  return `${name} difficulty${permadeath ? ", one life" : ""}`;
}

function Begin({
  worldId,
  currentId,
  restart,
  busy,
  onStart,
  onContinue,
  onCancel,
  error,
}: {
  worldId: string;
  currentId: string | null;
  restart: boolean;
  busy: boolean;
  onStart: (id: string, difficulty: Difficulty, permadeath: boolean, restart: boolean) => void;
  onContinue: (id: string) => void;
  onCancel?: () => void;
  error: string | null;
}) {
  const [list, setList] = useState<Character[] | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [difficulty, setDifficulty] = useState<Difficulty>("normal");
  const [permadeath, setPermadeath] = useState(false);
  useEffect(() => {
    api.characters(worldId).then((cs) => {
      // Your own heroes; each has their own story in this shared world.
      const mine = cs.filter((c) => c.owner === "player" && c.mine !== false);
      setList(mine);
      const living = mine.filter((c) => !c.dead);
      const current = living.find((c) => c.id === currentId);
      if (restart && current) setPick(current.id);
      else if (living.length) setPick((living.find((c) => c.id !== currentId) ?? living[living.length - 1]).id);
    });
  }, [worldId, currentId, restart]);

  if (!list) return <div className="page muted">Gathering your heroes…</div>;
  const living = list.filter((c) => !c.dead);
  const chosen = list.find((c) => c.id === pick) ?? null;
  const underWay = !!chosen?.adventure && !chosen.adventure.over;
  const startingOver = restart && chosen?.id === currentId;
  const carryOn = underWay && !startingOver;
  return (
    <div className="page">
      <div className="measure">
        <h1>{startingOver ? "Begin a new story" : "Who sets out?"}</h1>
        {living.length === 0 ? (
          <>
            <p className="lede">{list.length ? "Every hero of yours in this world has fallen. Make a new one." : "You'll need a hero first."}</p>
            <p className="begin-row">
              <a className="btn btn-primary" href={`#/world/${worldId}/characters/new`}>
                Create a character
              </a>
              {onCancel && (
                <button className="btn" onClick={onCancel}>
                  Back to the story
                </button>
              )}
            </p>
          </>
        ) : (
          <>
            <p className="lede">
              {startingOver
                ? "This starts your hero over from the world's opening scene. The world itself, and everyone else's stories, carry on."
                : "Pick your hero. Each of your heroes has their own story here, and picks up where they left off."}
            </p>
            <div className="pick-list" role="radiogroup" aria-label="Character">
              {list.map((c) => (
                <label key={c.id} className="pick" data-selected={pick === c.id || undefined} data-dead={c.dead || undefined}>
                  <input type="radio" name="hero" checked={pick === c.id} disabled={c.dead} onChange={() => setPick(c.id)} />
                  <span className="pick-name">{c.name}</span>
                  <span className="pick-facts">
                    {c.dead ? "Fallen" : `Level ${c.level} ${c.race.name} ${c.class.name}${c.subclass ? ` (${c.subclass.name})` : ""}`}
                    {!c.dead && (c.id === currentId ? " · playing now" : c.adventure && !c.adventure.over ? " · story under way" : " · not set out yet")}
                  </span>
                </label>
              ))}
            </div>
            {!carryOn && (
              <fieldset className="begin-settings">
                <legend>How hard should fights be?</legend>
                <div className="pick-list" role="radiogroup" aria-label="Difficulty">
                  {DIFFICULTIES.map((d) => (
                    <label key={d.key} className="pick" data-selected={difficulty === d.key || undefined}>
                      <input type="radio" name="difficulty" checked={difficulty === d.key} onChange={() => setDifficulty(d.key)} />
                      <span className="pick-name">{d.name}</span>
                      <span className="pick-facts">{d.text}</span>
                    </label>
                  ))}
                </div>
                <label className="check-row">
                  <input type="checkbox" checked={permadeath} onChange={(e) => setPermadeath(e.target.checked)} />
                  <span>
                    <strong>One life.</strong> If your hero falls in battle, they die and this story ends. Without it, a lost fight leaves
                    you beaten, robbed and alive.
                  </span>
                </label>
              </fieldset>
            )}
            {error && <div className="error">{error}</div>}
            <p className="begin-row">
              {carryOn ? (
                <button className="btn btn-primary" disabled={!chosen || busy} onClick={() => chosen && onContinue(chosen.id)}>
                  {`Continue ${chosen?.name}'s story`}
                </button>
              ) : (
                <button
                  className="btn btn-primary"
                  disabled={!chosen || busy}
                  onClick={() => chosen && onStart(chosen.id, difficulty, permadeath, !!chosen.adventure)}
                >
                  {startingOver ? "Start over" : "Begin the adventure"}
                </button>
              )}
              {onCancel && (
                <button className="btn" onClick={onCancel}>
                  Back to the story
                </button>
              )}
            </p>
          </>
        )}
      </div>
    </div>
  );
}

function StoryOver({ name, onRewind, onBegin }: { name: string; onRewind?: () => void; onBegin: () => void }) {
  return (
    <div className="story-over" role="status">
      <h2>{name}'s story is over</h2>
      <p>
        They died in battle. {onRewind ? "Go back to a save from before the fight, or begin" : "Begin"} again with another hero.
      </p>
      <p className="begin-row">
        {onRewind && (
          <button className="btn btn-primary" onClick={onRewind}>
            Rewind from a save
          </button>
        )}
        <button className="btn" onClick={onBegin}>
          Begin with another hero
        </button>
      </p>
    </div>
  );
}

// ---- the story log ---------------------------------------------------------------

function StoryLog({
  messages,
  character,
  pendingText,
  busy,
  notice,
  live,
  freshAfter,
  recap,
  day,
  autos,
  onRewind,
  quests,
  onQuest,
}: {
  quests: Quest[];
  onQuest?: (q: Quest, action: "accept" | "decline" | "abandon") => void;
  messages: PlayMessage[];
  character: Character;
  pendingText: string | null;
  busy: string | null;
  notice: string | null;
  live: string;
  freshAfter: number;
  recap: string | null;
  day: number;
  autos: SaveSlot[];
  onRewind?: (slot: SaveSlot) => void;
}) {
  // The autosave taken just before each thing the player said.
  const before = new Map(autos.map((a) => [a.message_id, a]));
  const end = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages.length, pendingText, busy, live]);

  return (
    <div className="story-log" aria-live="polite">
      <div className="story-col">
        {messages.map((m, i) => {
          const slot = m.kind === "player" && i > 0 ? before.get(messages[i - 1].id) : undefined;
          return (
            <Message
              key={m.id}
              m={m}
              name={character.name}
              first={i === 0}
              fresh={m.id > freshAfter}
              onRewind={slot && onRewind ? () => onRewind(slot) : undefined}
              quests={quests}
              onQuest={onQuest}
            />
          );
        })}
        {recap && (
          <aside className="recap" aria-label="Previously">
            <h3>Previously, by day {day}</h3>
            <Paragraphs text={recap} />
          </aside>
        )}
        {notice && <p className="msg-mark msg-notice"><span>{notice}</span></p>}
        {pendingText && (
          <div className="msg msg-player">
            <span className="speaker">{character.name}</span>
            <p>{pendingText}</p>
          </div>
        )}
        {busy && live && (
          <div className="msg msg-dm msg-live">
            <Paragraphs text={live} />
          </div>
        )}
        {busy && <p className="msg-waiting">{live ? "Still writing…" : busy}</p>}
        <div ref={end} />
      </div>
    </div>
  );
}

// What happened before, for a player coming back: the rolling summary of older events.
// (Until there is one, the story log above already shows everything.)
function recapText(s: PlayState): string | null {
  return s.recap?.trim() || null;
}

function Message({
  m,
  name,
  first,
  fresh,
  onRewind,
  quests,
  onQuest,
}: {
  m: PlayMessage;
  name: string;
  first: boolean;
  fresh: boolean;
  onRewind?: () => void;
  quests: Quest[];
  onQuest?: (q: Quest, action: "accept" | "decline" | "abandon") => void;
}) {
  switch (m.kind) {
    case "quest": {
      // An offer still waiting for an answer gets its card right in the story.
      const q = m.data.event === "offered" ? quests.find((x) => x.id === m.data.quest?.id && x.status === "offered") : undefined;
      if (q && onQuest) return <QuestCard q={q} busy={false} onAct={onQuest} compact />;
      return (
        <p className={`msg-mark msg-quest ${m.data.event ?? ""}`}>
          <span>{m.text}</span>
        </p>
      );
    }
    case "dm":
      return (
        <div className={`msg msg-dm${first ? " narration" : ""}`}>
          {first && m.data.title && <h2>{m.data.title}</h2>}
          <Paragraphs text={m.text} />
        </div>
      );
    case "chat":
      return (
        <div className="msg msg-chat">
          <span className="speaker">{m.data.name}, to the party</span>
          <p>{m.text}</p>
        </div>
      );
    case "skill":
      return (
        <p className={`msg-mark msg-skill${m.data.type === "level" ? " level" : ""}`}>
          <span>{m.text}</span>
        </p>
      );
    case "party":
      return (
        <p className="msg-mark msg-party">
          <span>{m.text}</span>
        </p>
      );
    case "player":
      return (
        <div className="msg msg-player">
          <span className="speaker">{m.data.name ?? name}</span>
          <p>{m.text}</p>
          {onRewind && (
            <button className="rewind-here" onClick={onRewind} title="Go back to just before you did this">
              Rewind to here
            </button>
          )}
        </div>
      );
    case "roll":
      return <RollCard m={m} fresh={fresh} />;
    case "camp":
      return (
        <div className="msg msg-dm msg-camp">
          <h3 className="camp-head">At camp</h3>
          <Paragraphs text={m.text} />
        </div>
      );
    case "companion":
      return (
        <div className="msg msg-player msg-companion">
          <span className="speaker">{m.data.name}</span>
          <p>{m.text}</p>
        </div>
      );
    case "combat":
      if (m.data.event === "start" || m.data.event === "end")
        return <p className={`msg-combat-mark ${m.data.status ?? "start"}`}>{m.text}</p>;
      return <CombatLine m={m} fresh={fresh} />;
    case "news":
      return (
        <div className="msg msg-news">
          <h3 className="camp-head">While you rested</h3>
          <ul>
            {(m.data.items ?? []).map((n: { text: string; day: number }, i: number) => (
              <li key={i}>{n.text}</li>
            ))}
          </ul>
        </div>
      );
    case "reputation":
      return (
        <p className={`msg-mark msg-reputation ${m.data.change > 0 ? "up" : "down"}`}>
          <span>{m.text}</span>
        </p>
      );
    default:
      return (
        <p className={`msg-mark msg-${m.kind}`}>
          <span>{m.text}</span>
        </p>
      );
  }
}

function RollCard({ m, fresh }: { m: PlayMessage; fresh: boolean }) {
  const { roll, check, success, natural } = m.data;
  const kept: number = roll.kept[0];
  const rolling = useTumble(fresh, 20, kept);
  return (
    <div className={`roll-card ${success ? "ok" : "fail"}${rolling.done ? "" : " rolling"}`}>
      <span className={`d20${rolling.done ? "" : " tumbling"}`} aria-hidden="true">
        <span>{rolling.face}</span>
      </span>
      <div>
        <div className="roll-what">
          {check.label} check{check.mode !== "normal" ? ` with ${check.mode}` : ""} to {check.reason}
        </div>
        <div className="roll-math num">
          {roll.rolls.length > 1 && <span className="muted">rolled {roll.rolls.join(" and ")}, kept {kept} · </span>}
          {kept}
          {roll.modifier !== 0 && ` ${roll.modifier > 0 ? "+" : "−"} ${Math.abs(roll.modifier)}`} = <strong>{roll.total}</strong> against DC{" "}
          {check.dc}
          {natural === 20 && " · natural 20"}
          {natural === 1 && " · natural 1"}
        </div>
      </div>
      <span className="verdict">{rolling.done ? (success ? "Success" : "Failure") : ""}</span>
    </div>
  );
}

// A short tumble of random faces before a fresh roll settles (skipped for reduced motion).
function useTumble(fresh: boolean, sides: number, final: number) {
  const still = !fresh || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const [face, setFace] = useState(still ? final : 1 + Math.floor(Math.random() * sides));
  const [done, setDone] = useState(still);
  useEffect(() => {
    if (still) return;
    const spin = window.setInterval(() => setFace(1 + Math.floor(Math.random() * sides)), 70);
    const stop = window.setTimeout(() => {
      window.clearInterval(spin);
      setFace(final);
      setDone(true);
    }, 650);
    return () => {
      window.clearInterval(spin);
      window.clearTimeout(stop);
    };
  }, [still, sides, final]);
  return { face, done };
}

// Dice faces with the modifier laid out: [14] + 5 = 19.
function DiceMath({ roll, extra }: { roll: { rolls: number[]; kept: number[]; modifier: number; total: number }; extra?: { kept: number[] } }) {
  const faces = [...roll.kept, ...(extra?.kept ?? [])];
  const total = roll.total + (extra ? faces.slice(roll.kept.length).reduce((a, b) => a + b, 0) : 0);
  return (
    <span className="dice-math num">
      {faces.map((f, i) => (
        <span key={i} className="die">
          {f}
        </span>
      ))}
      {roll.modifier !== 0 && <span className="mod">{roll.modifier > 0 ? `+ ${roll.modifier}` : `− ${Math.abs(roll.modifier)}`}</span>}
      {(faces.length > 1 || roll.modifier !== 0) && <span className="eq">= {total}</span>}
    </span>
  );
}

function CombatLine({ m, fresh }: { m: PlayMessage; fresh: boolean }) {
  const d = m.data;
  if (d.type === "attack") {
    const mine = d.attacker_side === "party";
    return (
      <p className={`msg-combat ${mine ? "mine" : "theirs"}${fresh ? " fresh" : ""}`}>
        <span className="who">{d.attacker}</span> → {d.target} with {d.attack_name}: <DiceMath roll={d.roll} />{" "}
        <span className="muted">vs AC {d.target_ac}</span>{" "}
        {d.hit ? (
          <>
            <strong>{d.crit ? "critical hit" : "hit"}</strong> for{" "}
            {d.damage ? <DiceMath roll={d.damage} extra={d.crit_extra} /> : null}{" "}
            <strong className="num">{d.damage_total}</strong> damage
            {d.target_down && <span className="down"> · {d.target} falls</span>}
            {d.rider && <Rider name={d.target} r={d.rider} />}
          </>
        ) : (
          <span className="muted">miss</span>
        )}
      </p>
    );
  }
  if (d.type === "power") {
    const mine = d.actor_side === "party";
    return (
      <div className={`msg-combat msg-power ${mine ? "mine" : "theirs"}${fresh ? " fresh" : ""}`}>
        <span className="who">{d.actor}</span> uses <strong>{d.power}</strong>
        {d.spent ? <span className="muted"> ({d.spent})</span> : null}
        <ul>
          {d.targets.map((t: any, i: number) => (
            <li key={i}>
              {t.name}:{" "}
              {d.effect === "attack" && (
                <>
                  <DiceMath roll={t.roll} /> <span className="muted">vs AC {t.ac}</span>{" "}
                  {t.hit ? (
                    <>
                      hit for <DiceMath roll={t.damage} /> <strong className="num">{t.damage_total}</strong>
                    </>
                  ) : (
                    <span className="muted">miss</span>
                  )}
                </>
              )}
              {d.effect === "blast" && (
                <>
                  save <DiceMath roll={t.save} /> <span className="muted">vs DC {t.dc}</span> {t.saved ? "saved, half" : "failed"}:{" "}
                  <strong className="num">{t.damage_total}</strong> damage
                </>
              )}
              {d.effect === "heal" && (
                <>
                  <DiceMath roll={t.roll} /> heals <strong className="num">{t.healed}</strong>
                </>
              )}
              {d.effect === "shield" && (
                <>
                  <DiceMath roll={t.roll} /> ward of <strong className="num">{t.ward}</strong>
                </>
              )}
              {d.effect === "strike" && (
                <>
                  <DiceMath roll={t.blow.roll} /> <span className="muted">vs AC {t.blow.target_ac}</span>{" "}
                  {t.blow.hit ? (
                    <>
                      hit for <strong className="num">{t.blow.damage_total}</strong>
                    </>
                  ) : (
                    <span className="muted">miss</span>
                  )}
                </>
              )}
              {t.down && <span className="down"> · falls</span>}
              {t.condition && <span className="cond"> · now {t.condition}</span>}
              {t.rider && <Rider name="" r={t.rider} />}
            </li>
          ))}
        </ul>
      </div>
    );
  }
  if (d.cards) {
    const theirs = d.side === "foe" || ["charge", "foe_guard", "buff", "phase", "stunned", "shaken", "flee", "yield", "afflict", "junk"].includes(d.type);
    const loud = ["phase", "charge", "down", "end"].includes(d.type);
    return (
      <p className={`msg-combat ${theirs ? "theirs" : "mine"}${loud ? ` event ev-${d.type}` : ""}${fresh ? " fresh" : ""}`}>{m.text}</p>
    );
  }
  const loud = ["special", "phase", "morale", "charge"].includes(d.type);
  return <p className={`msg-combat${loud ? ` event ev-${d.type}` : ""}${fresh ? " fresh" : ""}`}>{m.text}</p>;
}

function Rider({ name, r }: { name: string; r: { label: string; condition: string; save: any; dc: number; saved: boolean } }) {
  return (
    <span className="cond">
      {" "}
      · {r.label}: {name ? `${name} ` : ""}saves <DiceMath roll={r.save} /> <span className="muted">vs DC {r.dc}</span>{" "}
      {r.saved ? "and shrugs it off" : <strong>{`and is ${r.condition}`}</strong>}
    </span>
  );
}

// ---- what the player says ------------------------------------------------------

function Composer({
  state,
  busy,
  error,
  onSay,
  onChat,
  onRoll,
}: {
  state: PlayState;
  busy: string | null;
  error: string | null;
  onSay: (text: string) => Promise<boolean>;
  onChat?: (text: string) => Promise<boolean>;
  onRoll: () => void;
}) {
  const [text, setText] = useState("");
  const [talk, setTalk] = useState(false); // table talk: to the party, not the DM
  const input = useRef<HTMLTextAreaElement>(null);
  const play = state.play!;
  const check = play.pending_check;
  const inCombat = play.mode === "combat";

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    const said = text.trim();
    if (!said || busy) return;
    setText("");
    const ok = talk && onChat ? await onChat(said) : await onSay(said);
    if (!ok) setText(said); // keep what they wrote if the DM couldn't answer
    input.current?.focus();
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  if (inCombat) {
    return (
      <div className="composer">
        <p className="muted composer-note">
          {state.combat && "kind" in state.combat
            ? "You're in a fight. Play your cards above."
            : "You're in a fight. Choose your action in the panel on the right."}
        </p>
        {error && <div className="error">{error}</div>}
      </div>
    );
  }

  return (
    <form className="composer" onSubmit={submit}>
      {check && (
        <div className="check-call">
          <div>
            <strong>
              {check.name && check.hero !== state.character?.id ? `${check.name}'s ` : ""}
              {check.label} check, DC {check.dc}
            </strong>
            <span className="muted">
              {" "}
              to {check.reason} · {check.name && check.hero !== state.character?.id ? "their" : "your"} bonus {signed(check.modifier)}
              {check.mode !== "normal" && ` · ${check.mode}`}
            </span>
          </div>
          <button type="button" className="btn btn-primary" onClick={onRoll} disabled={!!busy}>
            Roll the d20
          </button>
        </div>
      )}
      {!check && play.suggestions.length > 0 && (
        <div className="suggestions" aria-label="Ideas">
          {play.suggestions.map((s) => (
            <button key={s} type="button" className="chip" onClick={() => setText(s)} disabled={!!busy}>
              {s}
            </button>
          ))}
        </div>
      )}
      {error && <div className="error">{error}</div>}
      <div className="say">
        <label className="sr-only" htmlFor="say">
          What do you do?
        </label>
        <textarea
          id="say"
          ref={input}
          rows={2}
          value={text}
          placeholder={
            talk
              ? "A word to the party. The DM hears it but won't answer."
              : check
                ? "Or do something else instead…"
                : "What do you do? Speak in quotes to talk to someone."
          }
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          disabled={!!busy}
        />
        <button className="btn btn-primary" disabled={!!busy || !text.trim()}>
          {talk ? "Say" : "Send"}
        </button>
      </div>
      {onChat && (
        <label className="talk-toggle small">
          <input type="checkbox" checked={talk} onChange={(e) => setTalk(e.target.checked)} /> Table talk: speak to the party, not the DM
        </label>
      )}
    </form>
  );
}

// ---- sidebar -----------------------------------------------------------------------

function HpBar({ hp, max, label }: { hp: number; max: number; label?: string }) {
  const pct = Math.max(0, Math.min(100, (hp / max) * 100));
  const tone = pct <= 25 ? "low" : pct <= 50 ? "mid" : "high";
  return (
    <div className={`hp-bar ${tone}`} role="meter" aria-valuemin={0} aria-valuemax={max} aria-valuenow={hp} aria-label={label ?? "Hit points"}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

function CharacterPanel({
  worldId,
  pc,
  day,
  clock,
  leveling,
  titles,
  wanted,
}: {
  worldId: string;
  pc: Character;
  day: number;
  clock?: WorldClock;
  leveling: Leveling | null;
  titles: Title[];
  wanted: Wanted[];
}) {
  return (
    <div className="pc-panel">
      <div className="kind" title="The world's clock: a day passes for every hour of real time while anyone is here">
        Day {day}
        {clock?.part ? ` · ${clock.part}, ${clock.time}` : ""}
      </div>
      <h2>
        <a href={`#/world/${worldId}/characters/${pc.id}`}>{pc.name}</a>
      </h2>
      <p className="muted small">
        Level {pc.level} {pc.race.name} {pc.class.name}
        {pc.subclass ? ` (${pc.subclass.name})` : ""}
      </p>
      {titles.length > 0 && <p className="pc-title">{titles[0].title}</p>}
      {wanted.length > 0 && (
        <p className="pc-wanted small">Wanted by {wanted.map((w) => w.name).join(", ")}</p>
      )}
      <div className="hp-line num">
        <span>
          <strong>{pc.hp}</strong>/{pc.max_hp} HP
        </span>
      </div>
      <HpBar hp={pc.hp} max={pc.max_hp} />
      <dl className="facts num">
        <dt>Armor class</dt>
        <dd>{pc.armor_class}</dd>
        <dt>Gold</dt>
        <dd>{pc.gold}</dd>
        <dt>Experience</dt>
        <dd>
          {pc.xp}
          {leveling?.xp_next ? ` / ${leveling.xp_next}` : ""} XP
        </dd>
      </dl>
      <ResourceLine res={pc.resources} />
    </div>
  );
}

function CombatPanel({
  fight,
  heroId,
  busy,
  potion,
  onAction,
  onOrder,
  onPotion,
}: {
  onOrder: (allyId: string, order: CompanionOrder, target?: string) => void;
  fight: CombatState;
  heroId: string;
  busy: boolean;
  potion: Item | null;
  onAction: (action: CombatActionKind, target?: string, ability?: string) => void;
  onPotion: (itemId: string) => void;
}) {
  const byId = Object.fromEntries(fight.combatants.map((c) => [c.id, c]));
  // Foes in turn order, so the default target is the next one to act.
  const enemies = fight.order.map((id) => byId[id]).filter((c) => c.side === "enemy" && c.alive);
  const [target, setTarget] = useState<string | null>(enemies[0]?.id ?? null);
  useEffect(() => {
    if (!enemies.some((e) => e.id === target)) setTarget(enemies[0]?.id ?? null);
  }, [enemies, target]);
  // Each player plays their own hero; the others' turns are theirs.
  const me = fight.combatants.find((c) => c.character_id === heroId && c.controlled === "player") ?? byId["pc"];
  const myTurn = !!me && fight.current === me.id;
  const now = byId[fight.current ?? ""];
  const friends = fight.combatants.filter((c) => c.side === "party" && c.controlled === "player").length > 1;
  const foe = target ? byId[target] : undefined;
  const allies = fight.combatants.filter((c) => c.side === "party" && c.alive);
  // Heals and wards go to whoever needs them most.
  const hurt = allies.some((c) => c.hp < c.max_hp);
  const neediest = allies.reduce((a, b) => (b.hp / b.max_hp < a.hp / a.max_hp ? b : a), me ?? allies[0]);

  return (
    <div className="combat-panel">
      <h2>Round {fight.round}</h2>
      {friends && now && !myTurn && (
        <p className="turn-note" aria-live="polite">
          {now.side === "enemy" ? "The foes are moving…" : `${now.name}'s turn${now.auto ? " (played by the game while they're away)" : ""}.`}
          {now.side === "party" && now.controlled === "player" && fight.turn_started ? <TurnClock since={fight.turn_started} seconds={fight.turn_seconds ?? 60} /> : null}
        </p>
      )}
      {friends && myTurn && fight.turn_started ? (
        <p className="turn-note mine" aria-live="polite">
          Your turn. <TurnClock since={fight.turn_started} seconds={fight.turn_seconds ?? 60} />
        </p>
      ) : null}
      <ol className="initiative" aria-label="Turn order">
        {fight.order.map((id) => {
          const c = byId[id];
          const isTarget = c.side === "enemy" && c.alive;
          return (
            <li key={id} className={`${c.side} ${c.alive ? "" : "down"} ${fight.current === id ? "current" : ""}`}>
              {isTarget ? (
                <button
                  className="combatant"
                  aria-pressed={target === id}
                  onClick={() => setTarget(id)}
                  title={c.description || undefined}
                >
                  <CombatantRow c={c} />
                </button>
              ) : (
                <div className="combatant">
                  <CombatantRow c={c} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
      <div className="combat-actions">
        {foe && !foe.reachable ? (
          <button
            className="btn btn-primary attack"
            disabled={busy || !myTurn}
            onClick={() => onAction("charge", foe.id)}
            title="Push past the front line to reach them. This first blow has disadvantage."
          >
            Charge {foe.name}
          </button>
        ) : (
          <button
            className="btn btn-primary attack"
            disabled={busy || !myTurn || !foe}
            onClick={() => onAction("attack", foe?.id)}
            title={me && me.attacks > 1 ? `You swing ${me.attacks} times; later swings move on if the first foe falls` : undefined}
          >
            Attack {foe?.name ?? ""}
            {me && me.attacks > 1 ? <span className="muted"> ×{me.attacks}</span> : null}
          </button>
        )}
        <button className="btn" disabled={busy || !myTurn} onClick={() => onAction("dodge")} title="Attacks against you have disadvantage until your next turn">
          Dodge
        </button>
        <button className="btn" disabled={busy || !myTurn} onClick={() => onAction("flee")} title="Roll to break away; harder against more foes">
          Flee
        </button>
        {(me?.powers ?? []).map((p) => {
          const friendly = p.effect === "heal" || p.effect === "shield";
          const who = friendly ? (p.area ? "everyone" : neediest?.name) : p.area ? "a group" : foe?.name ?? "";
          return (
            <button
              key={p.id}
              className="btn power-btn"
              disabled={busy || !myTurn || !p.ready || (!friendly && !target) || (p.effect === "heal" && !hurt)}
              title={p.effect === "heal" && !hurt ? "No one is hurt" : p.ready ? p.summary : p.why}
              onClick={() => onAction("ability", friendly ? neediest?.id : target ?? undefined, p.id)}
            >
              {p.name}
              {who ? <span className="muted"> → {who}</span> : null}
            </button>
          );
        })}
        {potion && (
          <button className="btn potion" disabled={busy || !myTurn} onClick={() => onPotion(potion.id)} title={`Heals ${potion.heal} HP; uses your turn`}>
            Drink {potion.name}
            {potion.qty > 1 ? ` (${potion.qty})` : ""}
          </button>
        )}
      </div>
      {me?.resources && <ResourceLine res={me.resources} />}
      {fight.combatants
        .filter((c) => c.side === "party" && c.controlled === "ai" && c.alive)
        .map((a) => (
          <div key={a.id} className="orders" role="group" aria-label={`Orders for ${a.name}`}>
            <span className="orders-who">{a.name}</span>
            <button className="btn small" aria-pressed={a.order === "free"} disabled={busy} onClick={() => onOrder(a.id, "free")}>
              Own judgment
            </button>
            <button
              className="btn small"
              aria-pressed={a.order === "focus"}
              disabled={busy || !foe}
              onClick={() => foe && onOrder(a.id, "focus", foe.id)}
              title="Attack only this foe until it falls"
            >
              {a.order === "focus" && a.focus_id ? `Focus ${byId[a.focus_id]?.name ?? ""}` : `Focus ${foe?.name ?? ""}`}
            </button>
            <button className="btn small" aria-pressed={a.order === "hold"} disabled={busy} onClick={() => onOrder(a.id, "hold")} title="Only heal or ward; otherwise dodge">
              Hold back
            </button>
          </div>
        ))}
      <p className="muted small">
        Pick a foe in the list, then attack or use an ability. Foes behind the line can only be reached by a charge, a ranged weapon or a
        spell. The game rolls every die; the DM tells the story when the fight ends.
      </p>
    </div>
  );
}

function CombatantRow({ c }: { c: CombatState["combatants"][number] }) {
  const state = c.out ? c.out : c.alive ? `${c.hp}/${c.max_hp}` : "down";
  return (
    <>
      <span className="init num">{c.initiative}</span>
      <span className="c-name">
        {c.name}
        {c.threat && <span className="threat"> {c.threat}</span>}
        {c.alive && c.side === "enemy" && c.band === "back" && <span className="tag back"> behind the line</span>}
        {c.alive && c.phase > 1 && <span className="tag phase"> enraged</span>}
        {c.alive && c.special && <span className="tag special" title="A special attack this foe can use"> {c.special}</span>}
        {c.dodging && <span className="tag"> dodging</span>}
        {c.ward > 0 && <span className="tag"> ward {c.ward}</span>}
        {c.alive && c.guarding && <span className="tag"> guarding</span>}
        {c.alive &&
          c.conditions.map((k) => (
            <span key={k.name} className="tag condition" title={`${k.text} (${k.rounds} more ${k.rounds === 1 ? "round" : "rounds"})`}>
              {" "}
              {k.name}
            </span>
          ))}
      </span>
      <span className="c-hp num">{state}</span>
      <HpBar hp={c.out ? 0 : c.hp} max={c.max_hp} label={`${c.name} hit points`} />
    </>
  );
}

/** Seconds left before the game takes the turn. */
function TurnClock({ since, seconds }: { since: number; seconds: number }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(t);
  }, []);
  const left = Math.max(0, Math.round(since + seconds - now));
  return <span className="muted"> {left ? `${left}s left.` : "Time's up: the game plays it."}</span>;
}

/** Spoils the party shares: need or pass on each. */
function LootShares({ state, worldId, onState }: { state: PlayState; worldId: string; onState: (s: PlayState) => void }) {
  const shares = state.play?.loot ?? [];
  const me = state.character?.id ?? "";
  if (!shares.length) return null;
  const claim = (id: string, choice: "need" | "pass") =>
    api
      .claimLoot(worldId, id, choice)
      .then(onState)
      .catch(() => {});
  return (
    <section className="loot-shares" aria-label="Spoils to share">
      <h3 className="side-head">Spoils to share</h3>
      <p className="muted small">Say need or pass. Those who need it roll; the highest takes it.</p>
      <ul>
        {shares.map((l) => (
          <li key={l.id}>
            <span className="party-name">{l.item.name}</span>
            {l.claims[me] ? (
              <span className="muted small"> You said {l.claims[me]}.</span>
            ) : (
              <span className="row">
                <button className="btn btn-small" onClick={() => claim(l.id, "need")}>
                  Need
                </button>
                <button className="btn btn-small" onClick={() => claim(l.id, "pass")}>
                  Pass
                </button>
              </span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
