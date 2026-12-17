import {
  type ApprovalsClient,
  type FeedClient,
  type FilesClient,
  feedPlace,
  feedText,
  type GoalsClient,
  type IdeasClient,
  type LibraryClient,
  type RunningClient,
} from "@enzo/chat";
import type {
  GatewayClient,
  Home,
  HomeHappened,
  HomeNeed,
  HomeOpens,
  Idea,
  Panel,
} from "@enzo/sdk";
import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { SessionApprovals } from "./Approval.tsx";
import { ago } from "./Feed.tsx";
import { Goals } from "./Goals.tsx";
import { briefBody } from "./Home.tsx";
import { Library } from "./Library.tsx";
import { Markdown, safeUrl } from "./Markdown.tsx";
import { type PanelActions, PanelCard } from "./Panel.tsx";
import { RunningNow } from "./Running.tsx";

export type HomeBoardClient = Pick<
  GatewayClient,
  | "home"
  | "dismissHappened"
  | "hidePanel"
  | "showPanel"
  | "refreshPanel"
  | "movePanel"
  | "deletePanel"
  | "keepInLibrary"
> &
  FeedClient &
  IdeasClient &
  GoalsClient &
  FilesClient &
  LibraryClient &
  RunningClient &
  ApprovalsClient;

/** Home is read at most this often, whatever arrives (ADR 0101 #3). */
export const HOME_EVERY_MS = 1000;
/** How long Home stays on screen before what it shows counts as seen. */
export const SEEN_AFTER_MS = 500;

/** The example panels on the New panel card: the keycap word, and what it asks for. */
const EXAMPLES = [
  { word: "Packages", words: "what is coming and when" },
  { word: "Weather", words: "this week where I live" },
  { word: "Stocks", words: "the ones I follow" },
] as const;

const why = (e: unknown) =>
  e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : String(e);

/** A band: its cards, one under the other. Not drawn when it holds nothing. */
function Band({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="band" aria-label={label}>
      {children}
    </section>
  );
}

/** The word on a Needs you keycap. */
const VERB: Record<HomeNeed["kind"], string> = {
  approval: "Review",
  drafts: "Review",
  watch: "Open",
  panel: "Preview",
};

/**
 * Home (ADR 0101): one request, `GET /home`, drawn as bands of cards. It reads again on what
 * the app hears (`refresh` changes), at most once a second, and marks the feed seen once it has
 * been on screen.
 */
export function HomeBoard({
  client,
  chat,
  version,
  refresh,
  unread,
  seenAfter = SEEN_AFTER_MS,
  onSeen,
  onOpenChat,
  onOpenNeed,
  onOpenSettings,
  onWrite,
  onStartIdea,
  onIdeasChange,
  onMakePanel,
}: {
  client: HomeBoardClient;
  /** The open chat, whose "approved for this session" list Home keeps (see `SessionApprovals`). */
  chat: string | null;
  /** The chat's items: a new list whenever they change. */
  version: unknown;
  /** Changes whenever Home may have changed: an event arrived, an approval was answered. */
  refresh: unknown;
  unread: number;
  seenAfter?: number;
  onSeen: (unread: number) => void;
  onOpenChat: (id: string) => void;
  /** A Needs you card that opens a chat opens it at its approval. */
  onOpenNeed: (opens: HomeOpens) => void;
  onOpenSettings: (to: "Accounts" | "Connections") => void;
  /** Puts words in the message box, to read and send. */
  onWrite: (text: string) => void;
  onStartIdea: (text: string) => Promise<boolean>;
  onIdeasChange: () => void;
  /** Sends "Make a panel: …" to Chat. */
  onMakePanel: (words: string) => void;
}) {
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const last = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reading = useRef(0);
  // What Happened showed stays until Home closes or the user dismisses it: marking it seen makes
  // the gateway stop listing it, and a card must not vanish under the user's eyes.
  const shown = useRef(new Map<string, HomeHappened>());
  const gone = useRef(new Set<string>());

  const read = useCallback(() => {
    last.current = Date.now();
    const mine = ++reading.current;
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    Promise.resolve()
      .then(() => client.home(zone))
      .then(
        (h) => {
          if (mine !== reading.current) return;
          const listed = new Set(h.happened.map((i) => i.key));
          const kept = [...shown.current.values()].filter(
            (i) => !listed.has(i.key) && !gone.current.has(i.key),
          );
          const happened = [...h.happened, ...kept];
          shown.current = new Map(happened.filter((i) => !i.running).map((i) => [i.key, i]));
          setHome({ ...h, happened });
          setError(null);
        },
        (e: unknown) => {
          if (mine === reading.current) setError(`Couldn't load Home: ${why(e)}`);
        },
      );
  }, [client]);

  /** Read again now, or as soon as a second has passed since the last read. */
  const request = useCallback(() => {
    if (timer.current) return; // one read is already waiting
    const wait = Math.max(0, last.current + HOME_EVERY_MS - Date.now());
    timer.current = setTimeout(() => {
      timer.current = null;
      read();
    }, wait);
  }, [read]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `refresh` is the redraw signal
  useEffect(request, [request, refresh]);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      reading.current++;
    },
    [],
  );

  // Seen once Home has been on screen: the newest of what it shows.
  const news = home?.happened.filter((h) => h.new && !h.running) ?? [];
  const newest = news
    .map((h) => h.at)
    .sort()
    .at(-1);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new `newest` is the signal
  useEffect(() => {
    if (!newest) return;
    const wait = setTimeout(() => {
      client.feedSeen(newest).then(
        (seen) => onSeen(seen.unread),
        () => {},
      );
    }, seenAfter);
    return () => clearTimeout(wait);
  }, [client, newest, seenAfter, onSeen, unread]);

  if (!home)
    return error ? (
      <p className="hcard muted" role="alert">
        {error}
      </p>
    ) : null;

  const mine = home.panels.filter((p) => !p.builtin && !p.hidden);
  const builtIns = home.panels.filter((p) => p.builtin && !p.hidden);
  const hidden = home.panels.filter((p) => p.hidden);
  const act = async (what: () => Promise<unknown>, failed: string) => {
    try {
      await what();
      setNote(null);
    } catch (e: unknown) {
      setNote(`${failed}: ${why(e)}`);
    }
    request();
  };

  const panelActions = (panel: Panel): PanelActions => {
    if (panel.builtin)
      return { onHide: () => void act(() => client.hidePanel(panel.key), "Couldn't hide it") };
    const at = mine.indexOf(panel);
    const id = Number(panel.key);
    return {
      onRefresh: () => void act(() => client.refreshPanel(id), "Couldn't refresh it"),
      ...(panel.chat_id ? { onEdit: () => onOpenChat(panel.chat_id as string) } : {}),
      onMove: (to) => void act(() => client.movePanel(id, to), "Couldn't move it"),
      canUp: at > 0,
      canDown: at < mine.length - 1,
      onRemove: () => void act(() => client.deletePanel(id), "Couldn't remove it"),
    };
  };

  const dismiss = async (item: HomeHappened) => {
    const before = home;
    gone.current.add(item.key);
    setHome({ ...home, happened: home.happened.filter((h) => h.key !== item.key) });
    try {
      await client.dismissHappened(item.key);
      setNote(null);
    } catch (e: unknown) {
      gone.current.delete(item.key);
      setHome(before);
      setNote(`Couldn't dismiss it: ${why(e)}`);
    }
  };

  const setup = home.setup;
  return (
    <>
      {error && (
        <p className="hcard muted" role="alert">
          {error}
        </p>
      )}
      {note && (
        <p className="hcard muted" role="alert">
          {note}
        </p>
      )}
      {setup && (
        <Band label="Set up">
          <section className="hcard setup" aria-label="Enzo can do more">
            <h2 className="display">Enzo can do more</h2>
            <p>{setup.text}</p>
            <button
              type="button"
              className="wide-cell"
              onClick={() => onOpenSettings(setup.step === "model" ? "Accounts" : "Connections")}
            >
              {setup.step === "model" ? "Connect a model account" : "Connect Google"}
            </button>
          </section>
        </Band>
      )}
      <SessionApprovals client={client} chat={chat} version={version} />
      {home.needs_you.length > 0 && (
        <Band label="Needs you">
          {home.needs_you.map((need, i) => (
            <NeedCard
              // biome-ignore lint/suspicious/noArrayIndexKey: a card has no id; the band is read whole
              key={i}
              need={need}
              onOpen={() =>
                need.opens.kind === "watch" ? onWrite(need.text) : onOpenNeed(need.opens)
              }
            />
          ))}
        </Band>
      )}
      {home.today && (
        <Band label="Today">
          <section className="hcard today" aria-label="Your brief">
            <h3 className="lead">
              <TodayLine text={home.today.headline} />
            </h3>
            <Markdown text={briefBody(home.today)} />
          </section>
        </Band>
      )}
      {home.happened.length > 0 && (
        <Band label="Happened">
          {home.happened.map((item) => (
            <HappenedCard
              key={item.key}
              item={item}
              onOpen={() =>
                onOpenChat(
                  item.needs_you ? (item.chat_id ?? item.conversation_id) : item.conversation_id,
                )
              }
              onDismiss={() => void dismiss(item)}
            />
          ))}
        </Band>
      )}
      {home.suggestions.length > 0 && (
        <Band label="Suggestions">
          {home.suggestions.map((idea) => (
            <SuggestionCard
              key={idea.id}
              idea={idea}
              client={client}
              onStart={onStartIdea}
              onChange={() => {
                onIdeasChange();
                request();
              }}
            />
          ))}
        </Band>
      )}
      <Band label="Panels">
        {builtIns.map((panel) => (
          <PanelCard
            key={panel.key}
            panel={panel}
            actions={panelActions(panel)}
            empty={BUILT_IN_EMPTY[panel.key]}
          >
            {panel.key === "goals" && <GoalsMore client={client} />}
            {panel.key === "ideas" && (
              <OwnIdeas
                client={client}
                onStart={onStartIdea}
                again={refresh}
                onChange={() => {
                  onIdeasChange();
                  request();
                }}
              />
            )}
            {panel.key === "saved" && <SavedMore client={client} onChange={request} />}
          </PanelCard>
        ))}
        {mine.map((panel) => (
          <PanelCard
            key={panel.key}
            panel={panel}
            actions={panelActions(panel)}
            empty={panel.refreshing ? <p className="pb shimmer">Filling it in…</p> : undefined}
          />
        ))}
        {hidden.length > 0 && (
          <p className="hidden-panels">
            Hidden:{" "}
            {hidden.map((p) => (
              <button
                key={p.key}
                type="button"
                className="link"
                onClick={() => void act(() => client.showPanel(p.key), "Couldn't show it")}
              >
                Show {p.title}
              </button>
            ))}
          </p>
        )}
        <details className="hcard running">
          <summary>Running and coming up</summary>
          <RunningNow client={client} />
        </details>
      </Band>
      <Band label="New panel">
        <NewPanel onMake={onMakePanel} />
      </Band>
    </>
  );
}

const BUILT_IN_EMPTY: Record<string, ReactNode> = {
  goals: (
    <p className="pb pb-empty">
      No open goals. Tell Enzo what you're working toward, like “renew my passport by March”.
    </p>
  ),
  saved: <p className="pb pb-empty">Nothing saved yet. Files Enzo makes for you land here.</p>,
  ideas: null,
};

/** The brief's headline in two tones: the day in bright words, the counts dimmer. */
function TodayLine({ text }: { text: string }) {
  const at = text.indexOf(":");
  if (at < 0) return <>{text}</>;
  return (
    <>
      <span>{text.slice(0, at + 1)}</span> <span className="dim">{text.slice(at + 1).trim()}</span>
    </>
  );
}

function NeedCard({ need, onOpen }: { need: HomeNeed; onOpen: () => void }) {
  const inside = (
    <>
      <span className="keycap">{VERB[need.kind]}</span> <span className="text">{need.text}</span>
    </>
  );
  const url = need.opens.kind === "url" && need.opens.url ? safeUrl(need.opens.url) : "";
  return (
    <section className="hcard action">
      {need.opens.kind === "url" ? (
        url ? (
          <a className="action-card" href={url} target="_blank" rel="noopener noreferrer">
            {inside}
          </a>
        ) : (
          <span className="action-card">{inside}</span>
        )
      ) : (
        <button type="button" className="action-card" onClick={onOpen}>
          {inside}
        </button>
      )}
    </section>
  );
}

function HappenedCard({
  item,
  onOpen,
  onDismiss,
}: {
  item: HomeHappened;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const said = feedText(item);
  return (
    <section className="hcard happened">
      <button type="button" className="open" onClick={onOpen}>
        {item.running ? (
          <span className="state shimmer" role="status">
            {said}
          </span>
        ) : (
          <>
            <span className="check" aria-hidden="true">
              ✓
            </span>
            <span className="state">{said}</span>
          </>
        )}
        <small>
          {feedPlace(item)}
          {!item.running && ` · ${ago(item.at)}`}
          {item.needs_you && item.card_open !== false && (
            <span className="pill waiting">Needs your OK</span>
          )}
        </small>
      </button>
      {!item.running && (
        <button type="button" className="x" aria-label={`Dismiss: ${said}`} onClick={onDismiss}>
          ×
        </button>
      )}
    </section>
  );
}

function SuggestionCard({
  idea,
  client,
  onStart,
  onChange,
}: {
  idea: Idea;
  client: IdeasClient;
  onStart: (text: string) => Promise<boolean>;
  onChange: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const close = async (status: "started" | "dismissed") => {
    try {
      // Started only once its new chat exists: if that fails, the idea stays.
      if (status === "started" && !(await onStart(idea.text))) {
        setError("Couldn't open a new chat for it, so it stays here: try again.");
        return;
      }
      await client.closeIdea(idea.id, status);
      onChange();
    } catch (e: unknown) {
      setError(`Couldn't change it: ${why(e)}`);
    }
  };
  return (
    <section className="hcard suggestion" aria-label={idea.text}>
      <p className="idea-text">{idea.text}</p>
      {idea.why && <p className="muted">{idea.why}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="buttons">
        <button
          type="button"
          className="keycap"
          aria-label={`Try: ${idea.text}`}
          onClick={() => void close("started")}
        >
          Try
        </button>
        <button
          type="button"
          className="ghost"
          aria-label={`Dismiss: ${idea.text}`}
          onClick={() => void close("dismissed")}
        >
          Dismiss
        </button>
      </div>
    </section>
  );
}

/** Under Goals: the full view (steps, evidence, check-ins, documents), for those who want it. */
function GoalsMore({ client }: { client: GoalsClient & FilesClient }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="more-below">
      <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide the details" : "Details"}
      </button>
      {open && <Goals client={client} />}
    </div>
  );
}

/** Inside Ideas: the user's own, each with Start and Dismiss, and the box that keeps a new one. */
function OwnIdeas({
  client,
  onStart,
  onChange,
  again,
}: {
  client: IdeasClient;
  onStart: (text: string) => Promise<boolean>;
  onChange: () => void;
  again: unknown;
}) {
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `again` is the reload signal
  useEffect(() => {
    let live = true;
    client.ideas().then(
      (all) => live && setIdeas(all.filter((i) => i.source === "user")),
      () => {},
    );
    return () => {
      live = false;
    };
  }, [client, again]);
  const keep = async (e: FormEvent) => {
    e.preventDefault();
    const text = typed.trim();
    if (!text) return;
    try {
      const kept = await client.addIdea(text);
      setTyped("");
      setError(null);
      setIdeas((all) => [kept, ...all.filter((i) => i.id !== kept.id)]);
      onChange();
    } catch (err: unknown) {
      setError(`Couldn't keep it: ${why(err)}`);
    }
  };
  const close = async (idea: Idea, status: "started" | "dismissed") => {
    try {
      if (status === "started" && !(await onStart(idea.text))) {
        setError("Couldn't open a new chat for it, so it stays here: try again.");
        return;
      }
      await client.closeIdea(idea.id, status);
      setIdeas((all) => all.filter((i) => i.id !== idea.id));
      onChange();
    } catch (err: unknown) {
      setError(`Couldn't change it: ${why(err)}`);
    }
  };
  return (
    <>
      {ideas.length > 0 && (
        <ul className="pb pb-list own-ideas">
          {ideas.map((idea) => (
            <li key={idea.id}>
              <span className="text">
                <span className="title">{idea.text}</span>
              </span>
              <span className="row-actions">
                <button
                  type="button"
                  className="link"
                  aria-label={`Start: ${idea.text}`}
                  onClick={() => void close(idea, "started")}
                >
                  Start
                </button>
                <button
                  type="button"
                  className="link"
                  aria-label={`Dismiss: ${idea.text}`}
                  onClick={() => void close(idea, "dismissed")}
                >
                  Dismiss
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {ideas.length === 0 && <p className="pb pb-empty">Things to do some day. Type one below.</p>}
      <form className="inline-add" onSubmit={(e) => void keep(e)}>
        <input
          aria-label="A new idea"
          placeholder="Learn to make sourdough…"
          value={typed}
          maxLength={300}
          onChange={(e) => setTyped(e.target.value)}
        />
        <button type="submit" className="keycap" disabled={!typed.trim()}>
          Keep
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
    </>
  );
}

/** Under Saved: `Add` keeps a file from the Enzo folder, and the whole Library opens inline. */
function SavedMore({
  client,
  onChange,
}: {
  client: Pick<GatewayClient, "keepInLibrary"> & LibraryClient;
  onChange: () => void;
}) {
  const [adding, setAdding] = useState(false);
  const [path, setPath] = useState("");
  const [all, setAll] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (!path.trim()) return;
    try {
      await client.keepInLibrary(path.trim());
      setPath("");
      setAdding(false);
      setError(null);
      onChange();
    } catch (err: unknown) {
      setError(`Couldn't keep it: ${why(err)}`);
    }
  };
  return (
    <div className="more-below">
      <div className="buttons">
        <button
          type="button"
          className="keycap"
          aria-expanded={adding}
          onClick={() => setAdding(!adding)}
        >
          Add
        </button>
        <button type="button" className="link" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Hide the Library" : "Library"}
        </button>
      </div>
      {adding && (
        <form className="inline-add" onSubmit={(e) => void add(e)}>
          <input
            aria-label="A file in your Enzo folder"
            placeholder="A file in your Enzo folder, like plans/trip.md"
            value={path}
            onChange={(e) => setPath(e.target.value)}
          />
          <button type="submit" className="keycap" disabled={!path.trim()}>
            Keep
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {all && <Library client={client} />}
    </div>
  );
}

function NewPanel({ onMake }: { onMake: (words: string) => void }) {
  const [words, setWords] = useState("");
  const box = useRef<HTMLInputElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const text = words.trim();
    if (!text) return;
    setWords("");
    onMake(text);
  };
  return (
    <section className="hcard new-panel" aria-label="Make a new panel">
      <form onSubmit={submit}>
        <label className="ask" htmlFor="new-panel-words">
          What should this panel show?
        </label>
        <div className="inline-add">
          <input
            ref={box}
            id="new-panel-words"
            value={words}
            maxLength={400}
            placeholder="my packages: what is coming and when"
            onChange={(e) => setWords(e.target.value)}
          />
          <button type="submit" className="keycap" disabled={!words.trim()}>
            Make
          </button>
        </div>
      </form>
      <ul className="examples" aria-label="Examples">
        {EXAMPLES.map((ex) => (
          <li key={ex.word}>
            <button
              type="button"
              className="keycap"
              onClick={() => {
                setWords(`${ex.word.toLowerCase()}: ${ex.words}`);
                box.current?.focus();
              }}
            >
              {ex.word}
            </button>
            <span className="muted">{ex.words}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
