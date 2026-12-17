import type { ApprovalsClient, ChatsClient, RunningClient } from "@enzo/chat";
import type {
  ChatSearch,
  ChatSummary,
  DeliveredFile,
  GatewayClient,
  Helper,
  Scheduled,
  Watch,
} from "@enzo/sdk";
import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { SessionApprovals } from "./Approval.tsx";
import { Files } from "./Files.tsx";

/** The Workbench (ADR 0067 #11) needs room for three columns; narrower, the top bar stays. */
export const WIDE = "(min-width: 1100px)";

/** Whether the window matches a media query, following it as it resizes. */
export function useMedia(media: string): boolean {
  const query = () => typeof window.matchMedia === "function" && window.matchMedia(media).matches;
  const [matches, setMatches] = useState(query);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(media);
    const changed = () => setMatches(list.matches);
    changed();
    list.addEventListener("change", changed);
    return () => list.removeEventListener("change", changed);
  }, [media]);
  return matches;
}

/** Whether the window is wide enough for the Workbench, following it as it resizes. */
export const useWide = (): boolean => useMedia(WIDE);

/** How many chats the rail shows at first, and how many more each "Show more" adds. */
export const CHATS_PAGE = 50;
/** The most chats the gateway lists in one call (`MAX_LISTED`): older ones are found by search. */
export const CHATS_MOST = 500;
/** The longest search the gateway takes, in characters. */
export const SEARCH_MOST = 300;

/** The user's chats: the main one first, then the most recently active (ADR 0059), up to
 * `limit`. Read again whenever `version` changes (a reply ended, another chat opened). */
export function useChats(
  client: Pick<ChatsClient, "conversations">,
  version: string,
  limit = CHATS_PAGE,
) {
  const [chats, setChats] = useState<ChatSummary[]>([]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the reload signal
  useEffect(() => {
    let live = true;
    Promise.resolve()
      .then(() => client.conversations(limit))
      .then(
        (list) => live && setChats(list),
        () => {},
      );
    return () => {
      live = false;
    };
  }, [client, version, limit]);
  return chats;
}

/** A run of chats under one heading in the rail. */
export interface ChatGroup {
  label: string;
  chats: ChatSummary[];
}

const DAY_MS = 86_400_000;

/** Chats under Today, Yesterday, Previous 7 days, Previous 30 days, then one heading per month
 * ("November", or "November 2025" in another year), in the user's own calendar. The list comes
 * newest first, so the groups do too. */
export function groupChats(chats: ChatSummary[], now = new Date()): ChatGroup[] {
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const label = (iso: string): string => {
    const when = new Date(iso);
    const at = when.getTime();
    if (at >= midnight) return "Today";
    if (at >= midnight - DAY_MS) return "Yesterday";
    if (at >= midnight - 7 * DAY_MS) return "Previous 7 days";
    if (at >= midnight - 30 * DAY_MS) return "Previous 30 days";
    const month = when.toLocaleString("en", { month: "long" });
    return when.getFullYear() === now.getFullYear() ? month : `${month} ${when.getFullYear()}`;
  };
  const groups: ChatGroup[] = [];
  for (const chat of chats) {
    const heading = label(chat.last_active);
    const last = groups.at(-1);
    if (last?.label === heading) last.chats.push(chat);
    else groups.push({ label: heading, chats: [chat] });
  }
  return groups;
}

/** "now", "40m", "10h", "3d", "5w": short enough for the rail. */
export function since(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60_000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.round(hours / 24);
  return days < 14 ? `${days}d` : `${Math.round(days / 7)}w`;
}

/** A chat's name in the rail and over the conversation. `first` is the open chat's first
 * message: the list is read again only after a reply, so a new chat is named at once. */
export function chatName(
  chat: ChatSummary | undefined,
  temporary: boolean,
  first?: string,
): string {
  if (temporary) return "Temporary chat";
  if (!chat) return first?.split("\n")[0]?.trim() || "New chat";
  if (chat.pinned && !chat.title) return "Main chat";
  return chat.title ?? "Untitled chat";
}

/** How long typing must pause before the search runs. */
export const SEARCH_WAIT_MS = 250;

/** The user's search of their chats (EZ-10): null while the box is empty. */
/** A search's results, or `failed` when the gateway could not run it (never "no match"). */
type Found = ChatSearch & { failed?: boolean };

function useChatSearch(search: (q: string) => Promise<ChatSearch>, q: string) {
  const [found, setFound] = useState<Found | null>(null);
  useEffect(() => {
    const words = q.trim();
    if (!words) {
      setFound(null);
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      search(words).then(
        (result) => live && setFound(result),
        () => live && setFound({ results: [], by_meaning: false, failed: true }),
      );
    }, SEARCH_WAIT_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [search, q]);
  return found;
}

export interface Place {
  key: string;
  label: string;
  /** Shown beside the label: "3 new". */
  count?: string | undefined;
  onClick: () => void;
}

/** What the user can do to one chat from the rail. */
export interface ChatActions {
  onRename: (id: string, title: string) => Promise<void>;
  /** Makes it the main chat, the one kept at the top (ADR 0059). */
  onMakeMain: (id: string) => Promise<void>;
  /** Moves it to the trash (ADR 0018). */
  onDelete: (id: string) => Promise<void>;
}

/** One chat in the rail: opens it, and a menu renames it, makes it the main chat or deletes it. */
function ChatRow({
  chat,
  here,
  busy,
  onOpen,
  actions,
}: {
  chat: ChatSummary;
  here: boolean;
  busy: boolean;
  onOpen: (id: string) => void;
  actions: ChatActions;
}) {
  const [mode, setMode] = useState<"idle" | "menu" | "rename" | "delete">("idle");
  const [title, setTitle] = useState("");
  const [failed, setFailed] = useState(false);
  const name = chatName(chat, false);
  const more = useRef<HTMLButtonElement>(null);
  const back = useRef(false);
  useEffect(() => {
    if (mode !== "idle" || !back.current) return;
    back.current = false;
    more.current?.focus(); // after the re-render: the ⋯ button is back
  }, [mode]);
  // Esc ends the menu, the rename or the delete question from any of its controls, never the
  // drawer around it; with nothing open, it goes on and closes the drawer.
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || mode === "idle") return;
    e.stopPropagation();
    back.current = true;
    setMode("idle");
  };
  const run = (act: () => Promise<void>) => {
    setFailed(false);
    act().then(
      () => setMode("idle"),
      () => setFailed(true),
    );
  };
  if (mode === "rename") {
    return (
      <li className="chat-row" onKeyDown={onKeyDown}>
        <form
          className="rename"
          onSubmit={(e) => {
            e.preventDefault();
            const words = title.trim();
            if (words && words !== name) run(() => actions.onRename(chat.id, words));
            else setMode("idle");
          }}
        >
          <input
            aria-label="New name for this chat"
            value={title}
            maxLength={120}
            // biome-ignore lint/a11y/noAutofocus: the user just asked to rename this chat
            autoFocus
            onChange={(e) => setTitle(e.target.value)}
          />
          <button type="submit">Save</button>
        </form>
        {failed && <p className="rail-error">Couldn't rename it. Try again.</p>}
      </li>
    );
  }
  if (mode === "delete") {
    return (
      <li className="chat-row" onKeyDown={onKeyDown}>
        <fieldset className="confirm" aria-label={`Delete ${name}?`}>
          <span>Delete “{name}”?</span>
          <button
            type="button"
            className="danger"
            onClick={() => run(() => actions.onDelete(chat.id))}
          >
            Delete
          </button>
          <button type="button" onClick={() => setMode("idle")}>
            Cancel
          </button>
        </fieldset>
        {failed && <p className="rail-error">Couldn't delete it. Try again.</p>}
      </li>
    );
  }
  return (
    <li className="chat-row" onKeyDown={onKeyDown}>
      <button
        type="button"
        className={here ? "room here" : "room"}
        aria-current={here ? "page" : undefined}
        disabled={busy && !here}
        onClick={() => onOpen(chat.id)}
        title={name}
      >
        <span className="name">{name}</span>
      </button>
      <button
        type="button"
        className="more"
        ref={more}
        aria-label={`More for ${name}`}
        aria-expanded={mode === "menu"}
        onClick={() => setMode(mode === "menu" ? "idle" : "menu")}
      >
        ⋯
      </button>
      {mode === "menu" && (
        <div className="row-menu" role="menu" aria-label={`${name} menu`}>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setTitle(name);
              setMode("rename");
            }}
          >
            Rename
          </button>
          {!chat.pinned && (
            <button
              type="button"
              role="menuitem"
              onClick={() => run(() => actions.onMakeMain(chat.id))}
            >
              Make main chat
            </button>
          )}
          <button
            type="button"
            role="menuitem"
            className="danger"
            disabled={busy && here}
            onClick={() => setMode("delete")}
          >
            Delete
          </button>
        </div>
      )}
      {failed && <p className="rail-error">That didn't work. Try again.</p>}
    </li>
  );
}

/**
 * The left column, and on narrow screens the drawer: the user's chats (the main one pinned, then
 * the rest by day and month, more on request), then places, the side panels.
 */
export function Rail({
  chats,
  here,
  temporary,
  busy,
  places,
  more,
  capped = false,
  onMore,
  onOpen,
  onNew,
  onTemporary,
  onMain,
  actions,
  search,
  className,
  children,
}: {
  chats: ChatSummary[];
  here: string;
  temporary: boolean;
  busy: boolean;
  places: Place[];
  /** Older chats exist beyond those listed. */
  more: boolean;
  /** The list holds as many chats as one call gives: older ones are reached by search. */
  capped?: boolean;
  onMore: () => void;
  onOpen: (id: string) => void;
  onNew: () => void;
  onTemporary: () => void;
  /** Opens the main chat, made the first time (ADR 0059). */
  onMain: () => void;
  actions: ChatActions;
  /** Finds chats by words and meaning (EZ-10). */
  search: (q: string) => Promise<ChatSearch>;
  className?: string | undefined;
  /** The brand, at the top. */
  children: ReactNode;
}) {
  const [q, setQ] = useState("");
  const found = useChatSearch(search, q);
  const main = chats.find((c) => c.pinned);
  const groups = groupChats(chats.filter((c) => !c.pinned));
  const row = (c: ChatSummary) => (
    <ChatRow
      key={c.id}
      chat={c}
      here={c.id === here}
      busy={busy}
      onOpen={onOpen}
      actions={actions}
    />
  );
  return (
    <nav className={className ? `rail ${className}` : "rail"} aria-label="Chats and places">
      {children}
      <div className="rail-new">
        <button type="button" className="primary" disabled={busy} onClick={onNew}>
          New chat
        </button>
        <button
          type="button"
          className="temp-new"
          disabled={busy}
          onClick={onTemporary}
          aria-label="Temporary chat"
          title="Enzo won't remember it"
        >
          Temporary
        </button>
      </div>
      <input
        type="search"
        className="rail-search"
        placeholder="Search chats"
        aria-label="Search chats"
        value={q}
        maxLength={SEARCH_MOST}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || !q) return;
          e.stopPropagation(); // Esc clears the words first; an empty box lets the drawer close
          setQ("");
        }}
      />
      {q.trim() ? (
        <div className="rail-scroll">
          {found && found.results.length > 0 && (
            <ul aria-label="Chats found">
              {found.results.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={c.id === here ? "room found here" : "room found"}
                    disabled={busy && c.id !== here}
                    onClick={() => {
                      setQ("");
                      onOpen(c.id); // the chat already open too: a drawer closes
                    }}
                  >
                    <span className="name">{c.title ?? "Untitled chat"}</span>
                    <small>{since(c.when)}</small>
                    <span className="line">{c.line}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {found?.failed && (
            <p className="muted rail-none" role="alert">
              Search didn't work. Try again.
            </p>
          )}
          {found && !found.failed && found.results.length === 0 && (
            <p className="muted rail-none">
              No chat matches.
              {!found.by_meaning && " Searched by words only: search by meaning is off."}
            </p>
          )}
        </div>
      ) : (
        <div className="rail-scroll">
          <p className="label">Main chat</p>
          <ul>
            {main ? (
              row(main)
            ) : (
              <li>
                <button type="button" className="room" disabled={busy} onClick={onMain}>
                  <span className="name">Main chat</span>
                </button>
              </li>
            )}
          </ul>
          {temporary && (
            <ul>
              <li>
                <button type="button" className="room here temp" aria-current="page">
                  <span className="name">Temporary chat</span>
                  <small>not kept</small>
                </button>
              </li>
            </ul>
          )}
          {groups.map((g) => (
            <section key={g.label} aria-label={g.label}>
              <p className="label">{g.label}</p>
              <ul>{g.chats.map(row)}</ul>
            </section>
          ))}
          {groups.length === 0 && !temporary && (
            <p className="muted rail-none">Your chats will show up here.</p>
          )}
          {more && (
            <button type="button" className="ghost show-more" onClick={onMore}>
              Show more chats
            </button>
          )}
          {capped && <p className="muted rail-none">Older chats: search finds them.</p>}
        </div>
      )}
      <ul className="places" aria-label="Places">
        {places.map((p) => (
          <li key={p.key}>
            <button
              type="button"
              className="place"
              onClick={p.onClick}
              aria-label={p.count ? `${p.label}, ${p.count}` : p.label}
            >
              <span className="name">{p.label}</span>
              {p.count && <span className="badge">{p.count}</span>}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export type BoardClient = ApprovalsClient & RunningClient & Pick<GatewayClient, "watches" | "file">;

interface Running {
  helpers: Helper[];
  watches: Watch[];
  scheduled: Scheduled[];
  /** How many kinds of action this chat approved for the session. */
  granted: number;
}

/**
 * The right column: what this chat waits on, what Enzo has running everywhere, the files made
 * in this chat and what was approved for this session. Read again when `version` changes.
 */
export function Board({
  client,
  chat,
  waiting,
  files,
  version,
  onShowWaiting,
  onOpenChat,
  working = false,
}: {
  client: BoardClient;
  chat: string | null;
  /** This chat is working: its links to other chats wait, as the rail's do. */
  working?: boolean;
  /** Approval cards open in this chat. */
  waiting: number;
  files: DeliveredFile[];
  /** The chat's items: a new list whenever they change (see `SessionApprovals`). */
  version: unknown;
  onShowWaiting: () => void;
  onOpenChat: (id: string) => void;
}) {
  const [running, setRunning] = useState<Running>({
    helpers: [],
    watches: [],
    scheduled: [],
    granted: 0,
  });
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the reload signal
  useEffect(() => {
    let live = true;
    const get = <T,>(call: () => Promise<T[]>) =>
      Promise.resolve()
        .then(call)
        .catch(() => [] as T[]);
    void Promise.all([
      get(() => client.helpers()),
      get(() => client.watches()),
      get(() => client.scheduled()),
      get(() => (chat ? client.sessionApprovals(chat) : Promise.resolve([]))),
    ]).then(([helpers, watches, scheduled, granted]) => {
      if (!live) return;
      setRunning({
        helpers: helpers.filter((h) => h.status === "working" || h.status === "waiting"),
        watches: watches.filter((w) => w.status === "on"),
        scheduled: scheduled.slice(0, 3),
        granted: granted.length,
      });
    });
    return () => {
      live = false;
    };
  }, [client, chat, version]);
  const busy = running.helpers.length + running.watches.length + running.scheduled.length;
  // Nothing waits, runs, was made or approved: the column gives its room to the chat.
  if (waiting === 0 && busy === 0 && files.length === 0 && running.granted === 0) return null;
  return (
    <aside className="board" aria-label="This chat">
      <section className="tile" aria-label="Waiting on you">
        <p className="label">Waiting on you</p>
        {waiting > 0 ? (
          <button type="button" className="primary" onClick={onShowWaiting}>
            {waiting === 1 ? "1 approval" : `${waiting} approvals`} in this chat
          </button>
        ) : (
          <p className="muted">Nothing. Enzo asks here before anything it can't take back.</p>
        )}
      </section>
      <section className="tile" aria-label="Running">
        <p className="label">Running</p>
        {busy === 0 && <p className="muted">Nothing running right now.</p>}
        <ul>
          {running.helpers.map((h) => (
            <li key={`h${h.id}`}>
              <span className={`dot ${h.status}`} aria-hidden="true" />
              {h.chat_id ? (
                <button
                  type="button"
                  className="link"
                  disabled={working && h.chat_id !== chat}
                  onClick={() => h.chat_id && onOpenChat(h.chat_id)}
                >
                  {h.title}
                </button>
              ) : (
                <span>{h.title}</span>
              )}
              <small>{h.status === "waiting" ? "needs you" : "helper"}</small>
            </li>
          ))}
          {running.watches.map((w) => (
            <li key={`w${w.id}`}>
              <span className="dot on" aria-hidden="true" />
              <span>{w.what}</span>
              <small>watch</small>
            </li>
          ))}
          {running.scheduled.map((s) => {
            // Running lists every chat's: a reminder set elsewhere opens its own chat.
            const where = s.chat_id ?? s.conversation_id;
            const elsewhere = where !== null && where !== chat;
            return (
              <li key={`s${s.id}`}>
                <span className="dot later" aria-hidden="true" />
                {elsewhere ? (
                  <button
                    type="button"
                    className="link"
                    disabled={working}
                    onClick={() => onOpenChat(where)}
                  >
                    {s.text}
                  </button>
                ) : (
                  <span>{s.text}</span>
                )}
                <small>
                  {s.next ?? s.kind}
                  {where === chat ? " · this chat" : ""}
                </small>
              </li>
            );
          })}
        </ul>
      </section>
      <section className="tile" aria-label="Made in this chat">
        <p className="label">Made in this chat</p>
        {files.length > 0 ? (
          <Files files={files} client={client} />
        ) : (
          <p className="muted">Files Enzo makes here show up here too.</p>
        )}
      </section>
      <SessionApprovals client={client} chat={chat} version={version} />
    </aside>
  );
}
