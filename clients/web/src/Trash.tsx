import { reasonOf, type TrashClient } from "@enzo/chat";
import type { TrashedChat } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";
import { ago } from "./Feed.tsx";

/** What the confirm row is asking about: one chat, or the whole trash. */
type Asking = { chat: TrashedChat } | "all" | null;

/**
 * Chats in the trash (ADR 0018): bring one back, delete one forever, or empty the trash.
 * Deleting forever asks first and can't be undone; memories and the files in the Enzo folder
 * stay. Nothing is ever deleted forever on its own.
 */
export function DeletedChats({ client }: { client: TrashClient }) {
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
      return `Brought back “${title(c)}”: it's in your chats again.`;
    }, "Couldn't bring it back");
  const erase = (c: TrashedChat) =>
    act(async () => {
      await client.deleteForever(c.id);
      return `Deleted “${title(c)}” forever.`;
    }, "Couldn't delete it");
  const empty = () =>
    act(async () => {
      const n = await client.emptyTrash();
      return `Deleted ${n} ${n === 1 ? "chat" : "chats"} forever.`;
    }, "Couldn't empty the trash");

  const n = chats?.length ?? 0;
  return (
    <div className="library deleted-chats">
      <p className="muted">
        Chats you delete wait here. Delete forever removes a chat's messages, its pictures and what
        Enzo kept from it to search. What Enzo made from it stays, like memories, goals, scheduled
        tasks, helpers' work and Library files. A backup made earlier still has it.
      </p>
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
                <button type="button" onClick={() => setAsking(null)}>
                  Keep
                </button>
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
                  className="ghost"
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
            <button type="button" onClick={() => setAsking(null)}>
              Keep
            </button>
          </fieldset>
        ) : (
          <div className="buttons">
            <button
              type="button"
              className="ghost"
              disabled={busy}
              onClick={() => setAsking("all")}
            >
              Empty trash
            </button>
          </div>
        ))}
    </div>
  );
}
