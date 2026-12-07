import type { ApprovalsClient, ChatsClient } from "@enzo/chat";
import type {
  ChatSearch,
  ChatSummary,
  DeliveredFile,
  GatewayClient,
  Helper,
  Scheduled,
  Watch,
} from "@enzo/sdk";
import { type ReactNode, useEffect, useState } from "react";
import { SessionApprovals } from "./Approval.tsx";
import { Files } from "./Files.tsx";

/** The Workbench (ADR 0067 #11) needs room for three columns; narrower, the top bar stays. */
export const WIDE = "(min-width: 1100px)";

/** Whether the window is wide enough for the Workbench, following it as it resizes. */
export function useWide(): boolean {
  const query = () => typeof window.matchMedia === "function" && window.matchMedia(WIDE).matches;
  const [wide, setWide] = useState(query);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(WIDE);
    const changed = () => setWide(list.matches);
    list.addEventListener("change", changed);
    return () => list.removeEventListener("change", changed);
  }, []);
  return wide;
}

/** The user's chats: the main one first, then the most recently active (ADR 0059). Read again
 * whenever `version` changes (a reply ended, another chat opened). */
export function useChats(client: Pick<ChatsClient, "conversations">, version: string) {
  const [chats, setChats] = useState<ChatSummary[]>([]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the reload signal
  useEffect(() => {
    let live = true;
    Promise.resolve()
      .then(() => client.conversations(20))
      .then(
        (list) => live && setChats(list),
        () => {},
      );
    return () => {
      live = false;
    };
  }, [client, version]);
  return chats;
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
function useChatSearch(search: (q: string) => Promise<ChatSearch>, q: string) {
  const [found, setFound] = useState<ChatSearch | null>(null);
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
        () => live && setFound({ results: [], by_meaning: false }),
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

/**
 * The left column: the user's chats (the main one pinned, then recent ones), then places — the
 * side panels the top bar holds on narrow screens.
 */
export function Rail({
  chats,
  here,
  temporary,
  busy,
  places,
  onOpen,
  onNew,
  onTemporary,
  onMain,
  search,
  children,
}: {
  chats: ChatSummary[];
  here: string;
  temporary: boolean;
  busy: boolean;
  places: Place[];
  onOpen: (id: string) => void;
  onNew: () => void;
  onTemporary: () => void;
  /** Opens the main chat, made the first time (ADR 0059). */
  onMain: () => void;
  /** Finds chats by words and meaning (EZ-10). */
  search: (q: string) => Promise<ChatSearch>;
  /** The brand, at the top. */
  children: ReactNode;
}) {
  const [q, setQ] = useState("");
  const found = useChatSearch(search, q);
  const main = chats.find((c) => c.pinned);
  const recent = chats.filter((c) => !c.pinned);
  const row = (c: ChatSummary) => (
    <li key={c.id}>
      <button
        type="button"
        className={c.id === here ? "room here" : "room"}
        aria-current={c.id === here ? "page" : undefined}
        disabled={busy && c.id !== here}
        onClick={() => c.id !== here && onOpen(c.id)}
      >
        <span className="name">{chatName(c, false)}</span>
        <small>{since(c.last_active)}</small>
      </button>
    </li>
  );
  return (
    <nav className="rail" aria-label="Chats and places">
      {children}
      <div className="rail-new">
        <button type="button" className="primary" disabled={busy} onClick={onNew}>
          New chat
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onTemporary}
          aria-label="Temporary chat"
          title="Enzo won't remember it"
        >
          ◌
        </button>
      </div>
      <input
        type="search"
        className="rail-search"
        placeholder="Search chats"
        aria-label="Search chats"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setQ("")}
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
                      if (c.id !== here) onOpen(c.id);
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
          {found && found.results.length === 0 && (
            <p className="muted rail-none">
              No chat matches.
              {!found.by_meaning && " Searched by words only: search by meaning is off."}
            </p>
          )}
        </div>
      ) : (
        <div className="rail-scroll">
          <p className="label">Pinned</p>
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
          {recent.length > 0 && (
            <>
              <p className="label">Recent</p>
              <ul aria-label="Recent chats">{recent.map(row)}</ul>
            </>
          )}
        </div>
      )}
      <p className="label">Places</p>
      <ul className="places">
        {places.map((p) => (
          <li key={p.key}>
            <button
              type="button"
              className="room"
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

export type BoardClient = ApprovalsClient &
  Pick<GatewayClient, "helpers" | "watches" | "scheduled" | "file">;

interface Running {
  helpers: Helper[];
  watches: Watch[];
  scheduled: Scheduled[];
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
}: {
  client: BoardClient;
  chat: string | null;
  /** Approval cards open in this chat. */
  waiting: number;
  files: DeliveredFile[];
  version: number;
  onShowWaiting: () => void;
  onOpenChat: (id: string) => void;
}) {
  const [running, setRunning] = useState<Running>({ helpers: [], watches: [], scheduled: [] });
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
    ]).then(([helpers, watches, scheduled]) => {
      if (!live) return;
      setRunning({
        helpers: helpers.filter((h) => h.status === "working" || h.status === "waiting"),
        watches: watches.filter((w) => w.status === "on"),
        scheduled: scheduled.slice(0, 3),
      });
    });
    return () => {
      live = false;
    };
  }, [client, version]);
  const busy = running.helpers.length + running.watches.length + running.scheduled.length;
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
          {running.scheduled.map((s) => (
            <li key={`s${s.id}`}>
              <span className="dot later" aria-hidden="true" />
              <span>{s.text}</span>
              <small>{s.next ?? s.kind}</small>
            </li>
          ))}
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
