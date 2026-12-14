import { type QuietClient, quietWords, reasonOf } from "@enzo/chat";
import type { QuietHours } from "@enzo/sdk";
import { type FormEvent, useEffect, useState } from "react";

/**
 * Quiet hours (ADR 0071): when Enzo's own reports make no notification. They still reach the
 * chat and the Feed, and one note comes when the window ends. Reminders still notify.
 */
export function Quiet({ client }: { client: QuietClient }) {
  const [quiet, setQuiet] = useState<QuietHours | null>(null);
  const [start, setStart] = useState("22:00");
  const [end, setEnd] = useState("07:30");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    client.quiet().then(
      (q) => {
        if (!live) return;
        setQuiet(q);
        if (q.start && q.end) {
          setStart(q.start);
          setEnd(q.end);
        }
      },
      (e: unknown) => live && setError(`Couldn't load quiet hours: ${reasonOf(e)}`),
    );
    return () => {
      live = false;
    };
  }, [client]);

  const act = async (change: () => Promise<QuietHours>) => {
    setError(null);
    try {
      setQuiet(await change());
    } catch (e) {
      setError(reasonOf(e));
    }
  };

  const save = (e: FormEvent) => {
    e.preventDefault();
    void act(() => client.setQuiet(start, end));
  };

  return (
    <section className="settings quiet" aria-label="Quiet hours">
      <h2>Quiet hours</h2>
      {quiet && <p className="muted">{quietWords(quiet)}</p>}
      <form onSubmit={save} className="quiet-form">
        <label>
          From
          <input type="time" value={start} onChange={(e) => setStart(e.target.value)} required />
        </label>
        <label>
          to
          <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} required />
        </label>
        <span className="quiet-actions">
          <button type="submit">Save</button>
          {quiet?.start && (
            <button
              type="button"
              className="ghost"
              onClick={() => void act(() => client.quietOff())}
            >
              Turn off
            </button>
          )}
        </span>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
