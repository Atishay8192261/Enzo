import { type ChatClient, type ChatsClient, forkPoints, reasonOf } from "@enzo/chat";
import { useEffect, useState } from "react";

/**
 * Fork (EZ-13): continue this chat in a new one from a message the user picks. The new chat
 * holds everything up to that message's reply; this one is left as it is.
 */
export function Fork({
  client,
  chat,
  onForked,
}: {
  client: Pick<ChatClient, "messages"> & Pick<ChatsClient, "forkConversation">;
  chat: string;
  /** Opens the new chat. */
  onForked: (id: string) => void;
}) {
  const [points, setPoints] = useState<ReturnType<typeof forkPoints> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forking, setForking] = useState(false);

  useEffect(() => {
    let live = true;
    client.messages(chat).then(
      (messages) => live && setPoints(forkPoints(messages)),
      (e: unknown) => live && setError(`Couldn't read this chat: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client, chat]);

  const fork = async (turns: number) => {
    setForking(true);
    try {
      const made = await client.forkConversation(chat, turns);
      onForked(made.id);
    } catch (err: unknown) {
      setError(`Couldn't fork it: ${reasonOf(err)}`);
    } finally {
      setForking(false);
    }
  };

  return (
    <div className="ideas">
      <h2>Fork this chat</h2>
      <p className="muted">
        Try another way from one of your messages: a new chat gets everything up to its reply. This
        chat stays as it is (Back returns to it).
      </p>
      {error && <p role="alert">{error}</p>}
      {points === null && !error && <p className="muted">Loading…</p>}
      {points?.length === 0 && <p className="muted">Nothing to fork yet: send a message first.</p>}
      <ul className="idea-items">
        {points?.map((p, i) => (
          <li key={p.turns} className="idea-item">
            <span className="idea-text">{p.text}</span>
            {i === 0 && <small>The whole chat</small>}
            <span className="idea-actions">
              <button
                type="button"
                disabled={forking}
                onClick={() => void fork(p.turns)}
                aria-label={`Fork from: ${p.text}`}
              >
                Fork from here
              </button>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
