import type { ChatsClient } from "@enzo/chat";
import type { ChatSearch, ChatSummary } from "@enzo/sdk";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

/** Room for the Home column beside the chat; narrower, Home is a place of its own. */
export const WIDE = "(min-width: 1024px)";
/** A tablet (768 to 1023px): the same two columns, Home and Chat half and half, as the reference app's. */
export const SPLIT = "(min-width: 768px)";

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

/** Whether the window is wide enough for the Workbench (a tablet's split counts), following it
 * as it resizes. */
export function useWide(): boolean {
  const wide = useMedia(WIDE);
  const split = useMedia(SPLIT);
  return wide || split;
}

/** How many chats the list shows at first, and how many more each "Show more" adds. */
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

/** "now", "40m", "10h", "3d", "5w": short enough for the list. */
export function since(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60_000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.round(hours / 24);
  return days < 14 ? `${days}d` : `${Math.round(days / 7)}w`;
}

/** A chat's name in the list of projects. `first` is the open chat's first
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

/** A search's results, or `failed` when the gateway could not run it (never "no match"). */
type Found = ChatSearch & { failed?: boolean };

/** The user's search of their chats (EZ-10): null while the box is empty. */
export function useChatSearch(search: (q: string) => Promise<ChatSearch>, q: string) {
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

/** What the user can do to one chat from the list of projects. */
export interface ChatActions {
  onRename: (id: string, title: string) => Promise<void>;
  /** Makes it the main chat, the one kept at the top (ADR 0059). */
  onMakeMain: (id: string) => Promise<void>;
  /** Moves it to the trash (ADR 0018). */
  onDelete: (id: string) => Promise<void>;
}

/** One chat in the list: opens it, and a menu renames it, makes it the main chat or deletes it. */
export function ChatRow({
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
  // page around it; with nothing open, it goes on.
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
        {failed && <p className="row-error">Couldn't rename it. Try again.</p>}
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
        {failed && <p className="row-error">Couldn't delete it. Try again.</p>}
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
      {failed && <p className="row-error">That didn't work. Try again.</p>}
    </li>
  );
}
