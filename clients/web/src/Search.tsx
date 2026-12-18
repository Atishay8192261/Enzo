import type { ChatsClient, LibraryClient } from "@enzo/chat";
import type { ChatFound, LibraryItem } from "@enzo/sdk";
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { saveFile } from "./Files.tsx";
import { Reader } from "./Library.tsx";
import { Icon } from "./Shell.tsx";
import { useDismiss } from "./Thread.tsx";

export const SEARCH_WAIT_MS = 200;
const SAVED_MOST = 5;

export type SearchClient = Pick<ChatsClient, "searchConversations"> &
  Pick<LibraryClient, "library" | "file" | "libraryText">;

/** The words with each hit of the query in bold. Elements, never HTML. */
export function Marked({ text, query }: { text: string; query: string }): ReactNode {
  const words = query.trim();
  if (!words) return text;
  const hits = text.split(new RegExp(`(${words.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "i"));
  // split with one capture group: the odd parts are the matches
  return hits.map((part, i) =>
    // biome-ignore lint/suspicious/noArrayIndexKey: parts of one string never reorder
    i % 2 === 1 ? <strong key={i}>{part}</strong> : <Fragment key={i}>{part}</Fragment>,
  );
}

/** "You: …" is the user's, "Enzo: …" is Enzo's; a line with neither is left-aligned. */
export function sideOf(line: string): { side: "left" | "right"; text: string } {
  const m = /^(You|Enzo): ([\s\S]*)$/.exec(line);
  return { side: m?.[1] === "You" ? "right" : "left", text: m ? (m[2] ?? "") : line };
}

const day = (iso: string) =>
  new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });

/** Cmd or Ctrl + K opens the search. */
export function useSearchShortcut(open: () => void) {
  const latest = useRef(open);
  latest.current = open;
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        latest.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

type Row = { key: string; chat: ChatFound } | { key: string; item: LibraryItem };

/** The search overlay: chats by name and matching line, and Saved files. */
export function SearchOverlay({
  client,
  onOpenChat,
  onClose,
}: {
  client: SearchClient;
  onOpenChat: (id: string) => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [chats, setChats] = useState<ChatFound[]>([]);
  const [saved, setSaved] = useState<LibraryItem[]>([]);
  const [asked, setAsked] = useState("");
  const [at, setAt] = useState(0);
  const [reading, setReading] = useState<LibraryItem | null>(null);
  // Escape steps back out of an open file first, then closes the search.
  useDismiss(() => (reading ? setReading(null) : onClose()));
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => box.current?.focus(), []);

  useEffect(() => {
    const words = q.trim();
    if (!words) {
      setChats([]);
      setSaved([]);
      setAsked("");
      return;
    }
    let live = true; // a later query makes this one stale
    const timer = setTimeout(() => {
      Promise.all([
        client.searchConversations(words).then(
          (r) => r.results,
          () => [] as ChatFound[],
        ),
        client.library(words).then(
          (r) => r.items.slice(0, SAVED_MOST),
          () => [] as LibraryItem[],
        ),
      ]).then(([found, items]) => {
        if (!live) return;
        setChats(found);
        setSaved(items);
        setAsked(words);
        setAt(0);
      });
    }, SEARCH_WAIT_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [client, q]);

  const [top, ...rest] = chats;
  const rows: Row[] = [
    ...(top ? [{ key: `chat-${top.id}`, chat: top }] : []),
    ...rest.map((chat) => ({ key: `chat-${chat.id}`, chat })),
    ...saved.map((item) => ({ key: `saved-${item.id}`, item })),
  ];
  const open = (row: Row) => {
    if ("chat" in row) onOpenChat(row.chat.id);
    else setReading(row.item);
  };
  const empty = asked !== "" && asked === q.trim() && rows.length === 0;

  const chatRow = (chat: ChatFound, n: number) => {
    const { side, text } = sideOf(chat.line);
    const id = `search-row-${n}`;
    return (
      <li key={chat.id} role="presentation">
        <button
          type="button"
          id={id}
          role="option"
          aria-selected={n === at}
          tabIndex={-1}
          className={`search-row ${side}`}
          onMouseMove={() => setAt(n)}
          onClick={() => open(rows[n] as Row)}
        >
          <span className="body">
            <span className="name">{chat.title ?? "Untitled chat"}</span>
            <span className="line">
              <Marked text={text} query={asked} />
            </span>
          </span>
          <small>{day(chat.when)}</small>
          <span className="go" aria-hidden="true">
            ›
          </span>
        </button>
      </li>
    );
  };
  const savedRow = (item: LibraryItem, n: number) => (
    <li key={item.id} role="presentation">
      <button
        type="button"
        id={`search-row-${n}`}
        role="option"
        aria-selected={n === at}
        tabIndex={-1}
        className="search-row"
        onMouseMove={() => setAt(n)}
        onClick={() => open(rows[n] as Row)}
      >
        <span className="body">
          <span className="name">
            <Marked text={item.title} query={asked} />
          </span>
          <span className="line">{item.kind.replace("_", " ")}</span>
        </span>
        <small>{day(item.updated_at)}</small>
        <span className="go" aria-hidden="true">
          ›
        </span>
      </button>
    </li>
  );

  const chatCount = chats.length;
  return createPortal(
    <div className="layer search-layer" role="dialog" aria-modal="true" aria-label="Search">
      <button
        type="button"
        className="thread-scrim"
        aria-label="Close the search"
        tabIndex={-1}
        onClick={onClose}
      />
      {reading ? (
        <div className="search-card reading">
          <Reader
            item={reading}
            client={client}
            onBack={() => setReading(null)}
            onSave={() =>
              void saveFile(
                client,
                reading.path,
                reading.location.split("/").pop() ?? reading.title,
              )
            }
          />
        </div>
      ) : (
        <div className="search-card">
          <div className="search-pill">
            <Icon name="search" />
            <input
              ref={box}
              type="text"
              role="combobox"
              aria-label="Search"
              aria-expanded={rows.length > 0}
              aria-controls="search-results"
              aria-activedescendant={rows.length > 0 ? `search-row-${at}` : undefined}
              placeholder="Search chats and saved files"
              autoComplete="off"
              spellCheck={false}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  if (rows.length)
                    setAt((n) => (n + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length);
                } else if (e.key === "Enter") {
                  e.preventDefault();
                  const row = rows[at];
                  if (row) open(row);
                }
              }}
            />
            {q && (
              <button
                type="button"
                className="round small"
                aria-label="Clear"
                onClick={() => {
                  setQ("");
                  box.current?.focus();
                }}
              >
                <Icon name="close" />
              </button>
            )}
          </div>
          {rows.length > 0 && (
            <div className="search-results" id="search-results" role="listbox" aria-label="Results">
              {top && (
                <section aria-label="Top hit">
                  <h3>Top hit</h3>
                  <ul>{chatRow(top, 0)}</ul>
                </section>
              )}
              {rest.length > 0 && (
                <section aria-label="Messages">
                  <h3>Messages</h3>
                  <ul>{rest.map((c, i) => chatRow(c, i + 1))}</ul>
                </section>
              )}
              {saved.length > 0 && (
                <section aria-label="Saved">
                  <h3>Saved</h3>
                  <ul>{saved.map((s, i) => savedRow(s, chatCount + i))}</ul>
                </section>
              )}
            </div>
          )}
          {empty && (
            <p className="search-empty muted" role="status">
              Nothing found for “{asked}”.
            </p>
          )}
        </div>
      )}
    </div>,
    document.body,
  );
}
