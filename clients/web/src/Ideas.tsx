import type { IdeasClient } from "@enzo/chat";
import type { Idea } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";
import { ago } from "./Feed.tsx";

/**
 * Ideas (ADR 0059): things to do some day — the user's own, and Enzo's suggestions with why.
 * Each stays until it is started (a new chat with it in the message box) or dismissed.
 */
export function Ideas({
  client,
  onStart,
  onChange,
}: {
  client: IdeasClient;
  /** Opens a new chat with the text in its box; false when it could not be made. */
  onStart: (text: string) => Promise<boolean>;
  /** Called after an idea was kept, started or dismissed: other parts that show them read again. */
  onChange?: () => void;
}) {
  const [ideas, setIdeas] = useState<Idea[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");

  useEffect(() => {
    let live = true;
    client.ideas().then(
      (open) => live && setIdeas(open),
      (e: unknown) => live && setError(`Couldn't load your ideas: ${why(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    const text = typed.trim();
    if (!text) return;
    try {
      const kept = await client.addIdea(text);
      setTyped("");
      setError(null);
      setIdeas((all) => [kept, ...(all ?? []).filter((i) => i.id !== kept.id)]);
      onChange?.();
    } catch (err: unknown) {
      setError(`Couldn't keep it: ${why(err)}`);
    }
  };

  const close = async (idea: Idea, status: "started" | "dismissed") => {
    try {
      // Started only once its new chat exists: if that fails, the idea stays here.
      if (status === "started" && !(await onStart(idea.text))) {
        setError("Couldn't open a new chat for it, so it stays here: try again.");
        return;
      }
      await client.closeIdea(idea.id, status);
      setIdeas((all) => (all ?? []).filter((i) => i.id !== idea.id));
      onChange?.();
    } catch (err: unknown) {
      setError(`Couldn't change it: ${why(err)}`);
    }
  };

  return (
    <div className="ideas">
      <h2>Ideas</h2>
      <p className="muted">
        Things to do some day: yours, and what Enzo suggests. Start one to talk it through.
      </p>
      <form className="idea-add" onSubmit={(e) => void add(e)}>
        <input
          aria-label="A new idea"
          placeholder="Learn to make sourdough…"
          value={typed}
          maxLength={300}
          onChange={(e) => setTyped(e.target.value)}
        />
        <button type="submit" disabled={!typed.trim()}>
          Keep
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {ideas === null && !error && <p className="muted">Loading…</p>}
      {ideas?.length === 0 && (
        <p className="muted">No ideas yet. Say “idea: …” in any chat, or type one above.</p>
      )}
      <ul className="idea-items">
        {ideas?.map((idea) => (
          <li key={idea.id} className="idea-item">
            <span className="idea-text">{idea.text}</span>
            <small>
              {idea.source === "enzo" ? (
                <>
                  <span className="pill">Enzo's suggestion</span> {idea.why}
                </>
              ) : (
                `Yours · ${ago(idea.created_at)}`
              )}
            </small>
            <span className="idea-actions">
              <button
                type="button"
                onClick={() => void close(idea, "started")}
                aria-label={`Start: ${idea.text}`}
              >
                Start
              </button>
              <button
                type="button"
                className="ghost"
                onClick={() => void close(idea, "dismissed")}
                aria-label={`Dismiss: ${idea.text}`}
              >
                Dismiss
              </button>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function why(e: unknown): string {
  return e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : String(e);
}
