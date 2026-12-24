import { reasonOf, type TrashClient } from "@enzo/chat";
import type { TrashedChat } from "@enzo/sdk";
import { useCallback, useEffect, useRef, useState } from "react";
import { draftChats, saveDraft } from "./draftStore.ts";
import { ago } from "./Feed.tsx";

/** The safe answer, focused as the question opens: a stray Enter or Space keeps the chat. */
function Keep({ onKeep }: { onKeep: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => button.current?.focus(), []);
  return (
    <button type="button" ref={button} onClick={onKeep}>
      Keep
    </button>
  );
}

/** What the confirm row is asking about: one chat, or the whole trash. */
type Asking = { chat: TrashedChat } | "all" | null;

/**
 * Chats in the trash (ADR 0018): bring one back, delete one forever, or empty the trash.
 * Deleting forever asks first and can't be undone; memories and the files in the Enzo folder
 * stay. Nothing is ever deleted forever on its own.
 */
export function DeletedChats({
  client,
  onRestored,
}: {
  client: TrashClient;
  /** A chat is back: the list of chats behind Settings reads itself again. */
  onRestored?: () => void;
}) {
  const [chats, setChats] = useState<TrashedChat[] | null>(null);
  const [asking, setAsking] = useState<Asking>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setChats(await client.trashedConversations(100));
    } catch (e: unknown) {
      setError(`Couldn't read the trash: ${reasonOf(e)}`);
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const act = async (work: () => Promise<string>, failed: string) => {
    setBusy(true);
    setError(null);
    setSaid(null);
    try {
      setSaid(await work());
    } catch (e: unknown) {
      setError(`${failed}: ${reasonOf(e)}`);
    } finally {
      setAsking(null);
      setBusy(false);
      await refresh();
    }
  };
  const title = (c: TrashedChat) => c.title ?? "Untitled chat";
  const restore = (c: TrashedChat) =>
    act(async () => {
      await client.restoreConversation(c.id);
      onRestored?.();
      return `Brought back “${title(c)}”: it's in your chats again.`;
    }, "Couldn't bring it back");
  const erase = (c: TrashedChat) =>
    act(async () => {
      await client.deleteForever(c.id);
      saveDraft(c.id, null); // its unsent draft goes with it (case A7)
      return `Deleted “${title(c)}” forever.`;
    }, "Couldn't delete it");
  const empty = () =>
    act(async () => {
      const gone = chats ?? [];
      const n = await client.emptyTrash();
      for (const c of gone) if (draftChats().includes(c.id)) saveDraft(c.id, null);
      return `Deleted ${n} ${n === 1 ? "chat" : "chats"} forever.`;
    }, "Couldn't empty the trash");

  const n = chats?.length ?? 0;
  return (
    <div className="library deleted-chats">
      <p className="muted deleted-intro">
        Delete forever removes a chat for good. Things Enzo made from it stay, and so do earlier
        backups.
      </p>
      <details className="what-stays">
        <summary>What stays?</summary>
        <p className="muted">
          <strong>Gone:</strong> the chat's messages, its long texts, what Enzo kept from it to
          search, and pictures no other chat shows.
        </p>
        <p className="muted">
          <strong>Stays:</strong> memories, people, goals, scheduled tasks, watches, ideas, tracked
          items, Home panels, Library files, helpers' work and workflow runs started from it,
          privacy rules you set in it for every chat, what Enzo spent, and pictures any of these
          name. Earlier backups keep the whole chat, and the database may hold deleted text on disk
          for a while.
        </p>
      </details>
      {said && <p role="status">{said}</p>}
      {error && <p role="alert">{error}</p>}
      {chats === null && !error && <p className="muted">Loading…</p>}
      {chats?.length === 0 && <p className="muted">The trash is empty.</p>}
      <ul className="library-items">
        {chats?.map((c) => (
          <li key={c.id} className="library-item">
            <span className="library-title">{title(c)}</span>
            <small>Deleted {ago(c.trashed_at)}</small>
            {asking !== null && asking !== "all" && asking.chat.id === c.id ? (
              <fieldset className="buttons confirm" aria-label={`Delete ${title(c)} forever?`}>
                <span>Delete it forever? This can't be undone.</span>
                <button
                  type="button"
                  className="danger"
                  disabled={busy}
                  onClick={() => void erase(c)}
                >
                  Delete forever
                </button>
                <Keep onKeep={() => setAsking(null)} />
              </fieldset>
            ) : (
              <div className="buttons">
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Restore ${title(c)}`}
                  onClick={() => void restore(c)}
                >
                  Restore
                </button>
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Delete ${title(c)} forever`}
                  onClick={() => setAsking({ chat: c })}
                >
                  Delete forever
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {n > 0 &&
        (asking === "all" ? (
          <fieldset className="buttons confirm" aria-label="Empty the trash?">
            <span>
              Delete all {n} {n === 1 ? "chat" : "chats"} forever? This can't be undone.
            </span>
            <button type="button" className="danger" disabled={busy} onClick={() => void empty()}>
              Delete all forever
            </button>
            <Keep onKeep={() => setAsking(null)} />
          </fieldset>
        ) : (
          <div className="buttons">
            <button type="button" disabled={busy} onClick={() => setAsking("all")}>
              Empty trash
            </button>
          </div>
        ))}
    </div>
  );
}
