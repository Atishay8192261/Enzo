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
  reasonOf,
} from "@enzo/chat";
import type {
  Automation,
  GatewayClient,
  Home,
  HomeConnect,
  HomeDeadline,
  HomeHappened,
  HomeNeed,
  HomeOpens,
  HomeSuggestion,
  Idea,
  Panel,
} from "@enzo/sdk";
import {
  type FormEvent,
  type HTMLAttributes,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { SessionApprovals } from "./Approval.tsx";
import { ago } from "./Feed.tsx";
import { Goals } from "./Goals.tsx";
import { briefBody } from "./Home.tsx";
import { Library } from "./Library.tsx";
import { Markdown, safeUrl } from "./Markdown.tsx";
import { type PanelActions, PanelCard } from "./Panel.tsx";
import { RunningNow } from "./Running.tsx";
import { ConnectHere, ConnectModel, type SignInClient, type SignInTo } from "./SignIn.tsx";
import { LONG_PRESS_MS, type MenuTarget } from "./Thread.tsx";
import { WidgetGrid } from "./WidgetGrid.tsx";

export type HomeBoardClient = Pick<
  GatewayClient,
  | "home"
  | "dismissHappened"
  | "dismissConnect"
  | "cancelWatch"
  | "hidePanel"
  | "showPanel"
  | "refreshPanel"
  | "saveHomeLayout"
  | "deletePanel"
  | "keepInLibrary"
  | "shareLocation"
  | "forgetLocation"
> &
  FeedClient &
  IdeasClient &
  GoalsClient &
  FilesClient &
  LibraryClient &
  RunningClient &
  ApprovalsClient &
  SignInClient;

/** Home is read at most this often, whatever arrives (ADR 0101 #3). */
export const HOME_EVERY_MS = 1000;
/** How long Home stays on screen before what it shows counts as seen. */
export const SEEN_AFTER_MS = 500;
/** How long a card shows Done after the turn it started has ended (ADR 0102 #4). */
export const DONE_MS = 30_000;
/** A card whose words started no chat turn in this long goes back to idle, with a note. */
export const START_WAIT_MS = 20_000;

/** The example panels on the New panel card: the keycap word, and what it asks for. */
const EXAMPLES = [
  { word: "Packages", words: "what is coming and when" },
  { word: "Weather", words: "this week where I live" },
  { word: "Stocks", words: "the ones I follow" },
] as const;

const why = reasonOf;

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
  deadline: "Open",
};

/** The words on a deadline card for each kind of mail. */
const KIND_WORD: Record<HomeDeadline["kind"], string> = {
  bill: "Bill",
  renewal: "Renewal",
  travel: "Travel",
  invite: "Invitation",
  delivery: "Delivery",
};

/** Only a Gmail address opens from a card: the address came from outside. */
const gmailUrl = (url: string): string => {
  try {
    const u = new URL(url);
    return u.protocol === "https:" && u.origin === "https://mail.google.com" ? u.href : "";
  } catch {
    return "";
  }
};

/** A card's state while a chat turn it started runs, then for a while after (ADR 0102 #4). */
type CardState = { phase: "working" | "done"; ran: boolean };

/** What Home's cards are doing. The app keeps one, so leaving Home and coming back keeps it. */
export interface CardStates {
  states: Record<string, CardState>;
  /** Cards that showed Done and went. */
  away: ReadonlySet<string>;
  /** Why the last card went back without a turn; the next start clears it. */
  stuck: string | null;
  /** Sends a card's words to the chat; the card works until that turn ends. */
  start: (key: string, text: string, then?: () => void) => void;
}

/**
 * Cards whose action started a chat turn: working while it runs, Done for 30 seconds after,
 * then gone (`onGone` asks Home to read again). A card whose words start no turn in 20 seconds
 * goes back, with `stuck` set (ADR 0102 #4).
 */
export function useCardStates(
  busy: boolean,
  onSend: (text: string) => void,
  onGone: () => void,
): CardStates {
  const [states, setStates] = useState<Record<string, CardState>>({});
  const [away, setAway] = useState<ReadonlySet<string>>(new Set());
  const [stuck, setStuck] = useState<string | null>(null);
  const live = useRef<Record<string, CardState>>({});
  const after = useRef(new Map<string, () => void>());
  const clocks = useRef(new Set<ReturnType<typeof setTimeout>>());
  // The latest of each, for clocks and a `start` that stays the same.
  const now = useRef({ busy, onSend, onGone });
  now.current = { busy, onSend, onGone };
  const put = useCallback((key: string, state: CardState | null) => {
    const next = { ...live.current };
    if (state) next[key] = state;
    else delete next[key];
    live.current = next;
    setStates(next);
  }, []);
  // A turn began and ended: the cards that started it are Done, then go after a while.
  useEffect(() => {
    for (const [key, card] of Object.entries(live.current)) {
      if (card.phase !== "working") continue;
      if (busy) {
        if (!card.ran) put(key, { ...card, ran: true });
      } else if (card.ran) {
        put(key, { phase: "done", ran: true });
        after.current.get(key)?.();
        after.current.delete(key);
        const clock = setTimeout(() => {
          clocks.current.delete(clock);
          put(key, null);
          setAway((all) => new Set(all).add(key));
          now.current.onGone();
        }, DONE_MS);
        clocks.current.add(clock);
      }
    }
  }, [busy, put]);
  useEffect(
    () => () => {
      for (const clock of clocks.current) clearTimeout(clock);
    },
    [],
  );
  const start = useCallback(
    (key: string, text: string, then?: () => void) => {
      setStuck(null);
      put(key, { phase: "working", ran: now.current.busy });
      if (then) after.current.set(key, then);
      now.current.onSend(text);
      // If Chat never starts the turn (the gateway is away), the card must not shimmer forever.
      const clock = setTimeout(() => {
        clocks.current.delete(clock);
        const card = live.current[key];
        if (card?.phase !== "working" || card.ran) return;
        put(key, null);
        after.current.delete(key);
        setStuck("Couldn't start that in Chat: try again.");
      }, START_WAIT_MS);
      clocks.current.add(clock);
    },
    [put],
  );
  return { states, away, stuck, start };
}

/** What a card needs to open the Copy/Reply menu on right-click or long press. */
type CardMenu = Pick<
  HTMLAttributes<HTMLElement>,
  | "onContextMenu"
  | "onKeyDown"
  | "onPointerDown"
  | "onPointerUp"
  | "onPointerMove"
  | "onPointerCancel"
>;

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
  onOpenAccounts,
  onGoogleSetup,
  askedInChat = false,
  onAccounts,
  onWrite,
  onStartIdea,
  onIdeasChange,
  onMakePanel,
  busy,
  onSend,
  onMenu,
  cards,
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
  /** Settings > Accounts: a model account that takes a key. */
  onOpenAccounts: () => void;
  /** This Enzo has no Google sign-in app: opens the steps to make one. */
  onGoogleSetup: () => void;
  /** The welcome in the chat beside Home asks for the next account already. */
  askedInChat?: boolean;
  /** An account was connected here. */
  onAccounts?: () => void;
  /** Puts words in the message box, to read and send. */
  onWrite: (text: string) => void;
  onStartIdea: (text: string) => Promise<boolean>;
  onIdeasChange: () => void;
  /** Sends "Make a panel: …" to Chat. */
  onMakePanel: (words: string) => void;
  /** A turn is running in the chat (the app's busy flag). */
  busy: boolean;
  /** Sends words to the main chat as a message. */
  onSend: (text: string) => void;
  /** Opens Copy and Reply on a card. */
  onMenu: (target: MenuTarget) => void;
  /** Card states kept by the app (`useCardStates`), so they outlast Home being closed. */
  cards?: CardStates;
}) {
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  /** The account just connected here: its card goes away, so its words show on top. */
  const [connected, setConnected] = useState<string | null>(null);
  // Arrange mode: the widgets show grips, a size switch and Hide.
  const [arranging, setArranging] = useState(false);
  const last = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reading = useRef(0);
  // What Happened showed stays until Home closes or the user dismisses it: marking it seen makes
  // the gateway stop listing it, and a card must not vanish under the user's eyes.
  const shown = useRef(new Map<string, HomeHappened>());
  const gone = useRef(new Set<string>());
  const press = useRef<ReturnType<typeof setTimeout> | null>(null);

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
  // Cards whose action started a chat turn; the app keeps them when it passes `cards`.
  const own = useCardStates(busy, onSend, request);
  const { states, away, stuck, start } = cards ?? own;
  useEffect(
    () => () => {
      if (press.current) clearTimeout(press.current);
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
    ) : (
      // Shown only if the read takes a while, so a quick load doesn't flash it.
      <p className="hcard muted home-loading" role="status">
        Loading Home…
      </p>
    );

  const onHome = home.panels.filter((p) => !p.hidden);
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

  // The user's arrangement: onHome at once, then kept for every app (hidden panels keep their place).
  const arrange = (order: string[], wide: string[]) => {
    const byKey = new Map(home.panels.map((p) => [p.key, p]));
    const all = [...order, ...home.panels.map((p) => p.key).filter((k) => !order.includes(k))];
    const wideSet = new Set(wide);
    setHome({
      ...home,
      panels: all.flatMap((k) => {
        const p = byKey.get(k);
        return p ? [{ ...p, wide: wideSet.has(k) }] : [];
      }),
    });
    void act(() => client.saveHomeLayout(all, wide), "Couldn't keep that layout");
  };
  const wideKeys = () => onHome.filter((p) => p.wide).map((p) => p.key);
  const hide = (key: string) => {
    setHome({
      ...home,
      panels: home.panels.map((p) => (p.key === key ? { ...p, hidden: true } : p)),
    });
    void act(() => client.hidePanel(key), "Couldn't hide it");
  };

  const panelActions = (panel: Panel): PanelActions => {
    const at = onHome.indexOf(panel);
    const keys = onHome.map((p) => p.key);
    const move = {
      onMove: (to: "up" | "down") => {
        const next = keys.filter((k) => k !== panel.key);
        next.splice(at + (to === "up" ? -1 : 1), 0, panel.key);
        arrange(next, wideKeys());
      },
      canUp: at > 0,
      canDown: at < onHome.length - 1,
    };
    if (panel.builtin)
      return {
        ...(panel.key === "weather" && !panel.asks
          ? { onForget: () => void act(() => client.forgetLocation(), "Couldn't forget it") }
          : {}),
        ...move,
        onHide: () => hide(panel.key),
      };
    const id = Number(panel.key);
    return {
      onRefresh: () => void act(() => client.refreshPanel(id), "Couldn't refresh it"),
      ...(panel.chat_id ? { onEdit: () => onOpenChat(panel.chat_id as string) } : {}),
      ...move,
      onRemove: () => void act(() => client.deletePanel(id), "Couldn't remove it"),
    };
  };

  const builtInCard = (panel: Panel) => (
    <PanelCard
      // These two list their rows below, each with its own actions: once, not twice.
      panel={
        panel.key === "ideas" || (panel.key === "automations" && panel.items?.length)
          ? { ...panel, blocks: [] }
          : panel
      }
      actions={panelActions(panel)}
      empty={
        (panel.key === "automations" && panel.items?.length) ||
        panel.asks ||
        panel.state === "failed"
          ? null
          : BUILT_IN_EMPTY[panel.key]
      }
      menu={menu()}
    >
      {panel.key === "automations" && (
        <AutomationRows client={client} items={panel.items ?? []} onChange={request} />
      )}
      {panel.asks === "google" && (
        <div className="share-location">
          <p className="pb pb-empty">
            {panel.key === "calendar"
              ? "See today's events here."
              : "See your newest unread mail here."}
          </p>
          <ConnectHere {...signIn} to="google" className="wide-cell">
            Connect Google
          </ConnectHere>
        </div>
      )}
      {panel.key === "weather" && panel.asks === "location" && (
        <ShareLocation client={client} onChange={request} />
      )}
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
  );
  const card = (key: string) => {
    const panel = onHome.find((p) => p.key === key);
    if (!panel) return null;
    return panel.builtin ? (
      builtInCard(panel)
    ) : (
      <PanelCard
        panel={panel}
        actions={panelActions(panel)}
        empty={panel.refreshing ? <p className="pb shimmer">Filling it in…</p> : undefined}
        menu={menu()}
      />
    );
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

  const dismissDeadline = async (d: HomeDeadline) => {
    const before = home;
    setHome({ ...home, needs_you: home.needs_you.filter((n) => n.deadline?.key !== d.key) });
    try {
      await client.dismissHappened(d.key);
      setNote(null);
    } catch (e: unknown) {
      setHome(before);
      setNote(`Couldn't dismiss it: ${why(e)}`);
    }
  };

  const dismissConnect = async (c: HomeConnect) => {
    const before = home;
    if (home.setup)
      setHome({
        ...home,
        setup: {
          ...home.setup,
          connect: home.setup.connect.filter((x) => x.service !== c.service),
        },
      });
    try {
      await client.dismissConnect(c.service);
      setNote(null);
    } catch (e: unknown) {
      setHome(before);
      setNote(`Couldn't dismiss it: ${why(e)}`);
    }
  };

  /** What each sign-in button on Home needs. */
  const signIn = {
    client,
    onGoogleSetup,
    onSignedIn: (_: SignInTo, text: string) => setConnected(text),
    onChange: () => {
      onAccounts?.();
      request();
    },
  };

  const openMenu = (el: HTMLElement, text: string) => {
    const r = el.getBoundingClientRect();
    if (!text.trim()) return;
    onMenu({
      text,
      side: "left",
      node: <p className="card-quote">{text}</p>,
      rect: { left: r.left, top: r.top, width: r.width, height: r.height },
    });
  };
  /** Right-click, long press or the menu key on a card: Copy and Reply with its words. */
  const menu = (text?: string): CardMenu => ({
    onContextMenu: (e) => {
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      e.preventDefault();
      openMenu(e.currentTarget, text ?? e.currentTarget.textContent ?? "");
    },
    onKeyDown: (e) => {
      if (e.key !== "ContextMenu" && !(e.key === "F10" && e.shiftKey)) return;
      e.preventDefault();
      openMenu(e.currentTarget, text ?? e.currentTarget.textContent ?? "");
    },
    onPointerDown: (e) => {
      if (e.pointerType !== "touch") return;
      const el = e.currentTarget;
      if (press.current) clearTimeout(press.current);
      press.current = setTimeout(() => openMenu(el, text ?? el.textContent ?? ""), LONG_PRESS_MS);
    },
    onPointerUp: () => press.current && clearTimeout(press.current),
    onPointerMove: () => press.current && clearTimeout(press.current),
    onPointerCancel: () => press.current && clearTimeout(press.current),
  });

  const setup = home.setup;
  const first = setup?.step && setup.text && !askedInChat ? setup : null;
  // The calendar and inbox ask for Google themselves, right where the mail or the events will be.
  const panelAsks = onHome.some((p) => p.asks === "google");
  const connect = (setup?.connect ?? []).filter((c) => c.service !== "google" || !panelAsks);
  const brief = home.today && briefBody(home.today);
  /** What the brief left out, unless a card or a widget on Home has the button for it already. */
  const briefAsks = (brief?.connect ?? []).filter(
    (service) =>
      !(service === "google" && (panelAsks || first?.step === "google")) &&
      !connect.some((c) => c.service === service),
  );
  return (
    <>
      {error && (
        <p className="hcard muted" role="alert">
          {error}
        </p>
      )}
      {(note ?? stuck) && (
        <p className="hcard muted" role="alert">
          {note ?? stuck}
        </p>
      )}
      {connected && (
        <p className="hcard muted" role="status">
          {connected}
        </p>
      )}
      {(first || connect.length > 0) && (
        <Band label="Set up">
          {first && (
            <section className="hcard setup" aria-label="Enzo can do more" {...menu()}>
              <h2 className="display">Enzo can do more</h2>
              <p>{first.text}</p>
              {first.step === "model" ? (
                <ConnectModel {...signIn} className="wide-cell" onOther={onOpenAccounts} />
              ) : (
                <ConnectHere {...signIn} to="google" className="wide-cell">
                  Connect Google
                </ConnectHere>
              )}
            </section>
          )}
          {connect.map((c) => (
            <ConnectCard
              key={c.service}
              connect={c}
              menu={menu(c.text)}
              signIn={signIn}
              onOther={onOpenAccounts}
              onDismiss={() => void dismissConnect(c)}
            />
          ))}
        </Band>
      )}
      <SessionApprovals client={client} chat={chat} version={version} />
      {home.needs_you.length > 0 && (
        <Band label="Needs you">
          {home.needs_you.map((need, i) =>
            need.kind === "deadline" && need.deadline ? (
              !away.has(`deadline:${need.deadline.key}`) && (
                <DeadlineCard
                  key={need.deadline.key}
                  deadline={need.deadline}
                  state={states[`deadline:${need.deadline.key}`]}
                  menu={menu(`${need.deadline.subject}, from ${need.deadline.sender}`)}
                  onRemind={(d) =>
                    start(`deadline:${d.key}`, `Remind me about ${d.subject} from ${d.sender}`)
                  }
                  onDismiss={(d) => void dismissDeadline(d)}
                />
              )
            ) : (
              <NeedCard
                // biome-ignore lint/suspicious/noArrayIndexKey: a card has no id; the band is read whole
                key={i}
                need={need}
                menu={menu(need.text)}
                onOpen={() =>
                  need.opens.kind === "watch" ? onWrite(need.text) : onOpenNeed(need.opens)
                }
              />
            ),
          )}
        </Band>
      )}
      {home.today && brief && (
        <Band label="Today">
          <section
            className="hcard today"
            aria-label="Your brief"
            {...menu(`${home.today.headline}\n\n${brief.text}`)}
          >
            <h3 className="lead">
              <TodayLine text={home.today.headline} />
            </h3>
            <Markdown text={brief.text} />
            {briefAsks.map((service) => (
              <ConnectHere key={service} {...signIn} to={service} className="wide-cell">
                Connect {service === "google" ? "Google" : "GitHub"}
              </ConnectHere>
            ))}
          </section>
        </Band>
      )}
      {home.happened.length > 0 && (
        <Band label="Happened">
          {home.happened.map((item) => (
            <HappenedCard
              key={item.key}
              item={item}
              menu={menu(feedText(item))}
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
          {home.suggestions
            .filter((idea) => !away.has(`idea:${idea.id}`))
            .map((idea) => (
              <SuggestionCard
                key={idea.id}
                idea={idea}
                client={client}
                state={states[`idea:${idea.id}`]}
                menu={menu(
                  idea.kind === "pattern" ? idea.parts.map((p) => p.text).join("") : idea.text,
                )}
                onSend={(text) =>
                  start(`idea:${idea.id}`, text, () => {
                    client.closeIdea(idea.id, "started").then(onIdeasChange, () => {});
                  })
                }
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
        {onHome.length > 0 && (
          <div className="widgets-head">
            <h2>Widgets</h2>
            <button
              type="button"
              className={arranging ? "ghost arrange on" : "ghost arrange"}
              aria-pressed={arranging}
              onClick={() => setArranging((on) => !on)}
            >
              {arranging ? "Done" : "Arrange"}
            </button>
          </div>
        )}
        <WidgetGrid
          widgets={onHome.map((p) => ({ key: p.key, title: p.title, wide: Boolean(p.wide) }))}
          editing={arranging}
          render={card}
          onArrange={arrange}
          onHide={hide}
        />
        {hidden.length > 0 && (
          <p className="hidden-panels">
            {arranging ? "Add back:" : "Hidden:"}{" "}
            {hidden.map((p) => (
              <button
                key={p.key}
                type="button"
                className="link"
                onClick={() => void act(() => client.showPanel(p.key), "Couldn't show it")}
              >
                {arranging ? `+ ${p.title}` : `Show ${p.title}`}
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
  weather: <p className="pb pb-empty">Getting today's weather…</p>,
  calendar: <p className="pb pb-empty">Nothing on your calendar today.</p>,
  inbox: <p className="pb pb-empty">No unread mail.</p>,
  automations: (
    <p className="pb pb-empty">
      Nothing runs on its own yet. Ask for one, like “every Friday, remind me to file hours”.
    </p>
  ),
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

function NeedCard({ need, menu, onOpen }: { need: HomeNeed; menu: CardMenu; onOpen: () => void }) {
  const inside = (
    <>
      <span className="keycap">{VERB[need.kind]}</span> <span className="text">{need.text}</span>
    </>
  );
  const url = need.opens.kind === "url" && need.opens.url ? safeUrl(need.opens.url) : "";
  return (
    <section className="hcard action" {...menu}>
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
  menu,
  onOpen,
  onDismiss,
}: {
  item: HomeHappened;
  menu: CardMenu;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const said = feedText(item);
  return (
    <section className="hcard happened" {...menu}>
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

/** The last part of a card: Done with a check, or the shimmer line while its turn runs. */
function Doing({ state }: { state: CardState | undefined }) {
  if (state?.phase === "done")
    return (
      <p className="done" role="status">
        <span className="check" aria-hidden="true">
          ✓
        </span>{" "}
        Done
      </p>
    );
  return null;
}

function SuggestionCard({
  idea,
  client,
  state,
  menu,
  onSend,
  onStart,
  onChange,
}: {
  idea: HomeSuggestion;
  client: IdeasClient;
  state: CardState | undefined;
  menu: CardMenu;
  /** Sends words to the chat; this card works until that turn ends. */
  onSend: (text: string) => void;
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
  const pattern = idea.kind === "pattern";
  const working = state?.phase === "working";
  const every = idea.routine?.weekday ? `Every ${idea.routine.weekday}` : "Every day";
  return (
    <section className="hcard suggestion" aria-label={idea.text} {...menu}>
      {pattern ? (
        <p className={working ? "idea-text shimmer" : "idea-text"}>
          {idea.parts.map((part, i) =>
            // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one fixed sentence
            part.strong ? <b key={i}>{part.text}</b> : <span key={i}>{part.text}</span>,
          )}
        </p>
      ) : (
        <>
          <p className="idea-text">{idea.text}</p>
          {idea.why && <p className="muted">{idea.why}</p>}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {state?.phase === "done" ? (
        <Doing state={state} />
      ) : (
        <div className="buttons">
          {pattern ? (
            // A pattern offers its routine (when the asks show one) and a playbook (ADR 0102 #1).
            <>
              {idea.routine && idea.schedule_text && (
                <button
                  type="button"
                  className="keycap"
                  disabled={working}
                  onClick={() => onSend(idea.schedule_text as string)}
                >
                  {every}
                </button>
              )}
              <button
                type="button"
                className="keycap"
                disabled={working}
                onClick={() => onSend(idea.text)}
              >
                Playbook
              </button>
            </>
          ) : (
            <button
              type="button"
              className="keycap"
              aria-label={`Try: ${idea.text}`}
              onClick={() => void close("started")}
            >
              Try
            </button>
          )}
          <button
            type="button"
            className="ghost"
            aria-label={`Dismiss: ${idea.text}`}
            disabled={working}
            onClick={() => void close("dismissed")}
          >
            Dismiss
          </button>
        </div>
      )}
    </section>
  );
}

/** Words with the given pieces drawn bright and the rest dimmer. */
function Emphasis({ text, words }: { text: string; words: string[] }) {
  const found = words.filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (found.length === 0) return <>{text}</>;
  return (
    <>
      {text.split(new RegExp(`(${found.join("|")})`)).map((part, i) =>
        // Odd places are what matched.
        // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one fixed string
        i % 2 === 1 ? <b key={i}>{part}</b> : <span key={i}>{part}</span>,
      )}
    </>
  );
}

function ConnectCard({
  connect,
  menu,
  signIn,
  onOther,
  onDismiss,
}: {
  connect: HomeConnect;
  menu: CardMenu;
  signIn: Pick<
    Parameters<typeof ConnectHere>[0],
    "client" | "onChange" | "onSignedIn" | "onGoogleSetup"
  >;
  /** A model account other than ChatGPT. */
  onOther: () => void;
  onDismiss: () => void;
}) {
  const dismiss = (
    <button
      type="button"
      className="x"
      aria-label={`Dismiss: connect ${connect.label}`}
      onClick={onDismiss}
    >
      ×
    </button>
  );
  return (
    <section className="hcard connect" aria-label={`Connect ${connect.label}`} {...menu}>
      <p className="text">
        <Emphasis text={connect.text} words={[connect.label, connect.reason]} />
      </p>
      {connect.service === "model" ? (
        <>
          <button type="button" className="keycap" onClick={onOther}>
            Connect
          </button>
          {dismiss}
        </>
      ) : (
        <ConnectHere {...signIn} to={connect.service} className="keycap" beside={dismiss}>
          Connect
        </ConnectHere>
      )}
    </section>
  );
}

/** Mail with a date to act on. Its sender and subject are outside text: drawn as text only. */
function DeadlineCard({
  deadline,
  state,
  menu,
  onRemind,
  onDismiss,
}: {
  deadline: HomeDeadline;
  state: CardState | undefined;
  menu: CardMenu;
  onRemind: (d: HomeDeadline) => void;
  onDismiss: (d: HomeDeadline) => void;
}) {
  const url = gmailUrl(deadline.gmail_url);
  const working = state?.phase === "working";
  return (
    <section
      className="hcard deadline"
      aria-label={`${KIND_WORD[deadline.kind]}: ${deadline.subject}`}
      {...menu}
    >
      <p className={working ? "subject shimmer" : "subject"}>{deadline.subject}</p>
      <small className="from">
        <span className="kind">{KIND_WORD[deadline.kind]}</span> · {deadline.sender}
        {deadline.at && ` · ${ago(deadline.at)}`}
      </small>
      {state?.phase === "done" ? (
        <Doing state={state} />
      ) : (
        <div className="buttons">
          <button
            type="button"
            className="keycap"
            disabled={working}
            onClick={() => onRemind(deadline)}
          >
            Remind me
          </button>
          {url ? (
            <a className="keycap" href={url} target="_blank" rel="noopener noreferrer">
              Open
            </a>
          ) : (
            <span className="keycap" aria-disabled="true">
              Open
            </span>
          )}
          <button
            type="button"
            className="x"
            aria-label={`Dismiss: ${deadline.subject}`}
            disabled={working}
            onClick={() => onDismiss(deadline)}
          >
            ×
          </button>
        </div>
      )}
    </section>
  );
}

/** The Automations panel: what runs on its own, each with when it runs next and Cancel (asks first). */
function AutomationRows({
  client,
  items,
  onChange,
}: {
  client: Pick<GatewayClient, "cancelScheduled" | "cancelWatch" | "deletePanel">;
  items: Automation[];
  onChange: () => void;
}) {
  const [asking, setAsking] = useState<string | null>(null);
  const [cancelled, setCancelled] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const idOf = (a: Automation) => `${a.kind}:${a.id}`;
  const cancel = async (a: Automation) => {
    setAsking(null);
    try {
      if (a.kind === "watch") await client.cancelWatch(a.id);
      else if (a.kind === "panel") await client.deletePanel(a.id);
      else await client.cancelScheduled(a.id);
      setError(null);
      setCancelled((all) => new Set(all).add(idOf(a)));
      onChange();
    } catch (e: unknown) {
      setError(`Couldn't cancel it: ${why(e)}`);
    }
  };
  const rows = items.filter((a) => !cancelled.has(idOf(a)));
  return (
    <>
      {rows.length > 0 && (
        <ul className="pb pb-list autos">
          {rows.map((a) => (
            <li key={idOf(a)}>
              <span className="text">
                <span className="title">{a.text}</span>
                {a.next && <span className="detail">{a.next}</span>}
              </span>
              {asking === idOf(a) ? (
                <span className="row-actions" role="alertdialog" aria-label="Cancel this?">
                  <span>Cancel this?</span>
                  <button type="button" className="link" onClick={() => void cancel(a)}>
                    Yes
                  </button>
                  <button type="button" className="link" onClick={() => setAsking(null)}>
                    No
                  </button>
                </span>
              ) : (
                <span className="row-actions">
                  <button
                    type="button"
                    className="link"
                    aria-label={`Cancel: ${a.text}`}
                    onClick={() => setAsking(idOf(a))}
                  >
                    Cancel
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert">{error}</p>}
    </>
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
/** The weather panel's ask: nothing about where the user is leaves the browser until they press
 * Share, and then only the rounded coordinates, to their own Enzo. */
function ShareLocation({
  client,
  onChange,
}: {
  client: Pick<GatewayClient, "shareLocation">;
  onChange: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const share = () => {
    if (!navigator.geolocation) {
      setError("This browser can't tell Enzo where you are.");
      return;
    }
    setAsking(true);
    setError(null);
    navigator.geolocation.getCurrentPosition(
      async ({ coords }) => {
        try {
          await client.shareLocation(coords.latitude, coords.longitude, localUnit());
          onChange();
        } catch (e: unknown) {
          setError(`Couldn't share it: ${why(e)}`);
        } finally {
          setAsking(false);
        }
      },
      (e) => {
        setAsking(false);
        setError(
          e.code === e.PERMISSION_DENIED
            ? "Location is off for this page. Turn it on in the browser to see the weather."
            : "Couldn't find where you are. Try again in a moment.",
        );
      },
      { maximumAge: 30 * 60 * 1000, timeout: 15000 },
    );
  };
  return (
    <div className="share-location">
      <p className="pb pb-empty">See today's weather where you are.</p>
      <button type="button" className="wide-cell" onClick={share} disabled={asking}>
        {asking ? "Finding you…" : "Share your location"}
      </button>
      {error && (
        <p className="pb pb-failed" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** Fahrenheit where the browser's region uses it, Celsius everywhere else. */
export function localUnit(locale = navigator.language): "fahrenheit" | "celsius" {
  const region = (() => {
    try {
      return new Intl.Locale(locale).maximize().region;
    } catch {
      return undefined;
    }
  })();
  return region && ["US", "LR", "MM", "BS", "BZ", "KY", "PW"].includes(region)
    ? "fahrenheit"
    : "celsius";
}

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
