import { type AboutClient, reasonOf } from "@enzo/chat";
import type { AboutYou } from "@enzo/sdk";
import { useEffect, useState } from "react";

/**
 * About you (ADR 0061): what Enzo should always keep in mind about the user and how they like
 * answers. Sent with every message; saved only over the text the user opened, never a secret.
 */
export function About({ client }: { client: AboutClient }) {
  const [about, setAbout] = useState<AboutYou | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    client.about().then(
      (a) => {
        setAbout(a);
        setDraft(a.text);
      },
      (e: unknown) => setError(`Couldn't load About you: ${reasonOf(e)}`),
    );
  }, [client]);

  const save = async () => {
    if (!about) return;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const saved = await client.saveAbout(draft, about.seen);
      setAbout(saved);
      setDraft(saved.text);
      setDone(saved.text ? "Saved. Enzo keeps it in mind from your next message." : "Cleared.");
    } catch (e: unknown) {
      setError(reasonOf(e));
    } finally {
      setBusy(false);
    }
  };

  const changed = about !== null && draft.trim() !== about.text;
  return (
    <section className="settings about" aria-label="About you">
      <h2>About you</h2>
      <p className="muted">
        How you like answers and what Enzo should always keep in mind, e.g. “short bullet points,
        metric units, I'm vegetarian”. Sent with every message. It never turns off approvals.
      </p>
      {about?.problem && <p role="alert">Not used: {about.problem}.</p>}
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      {about === null && !error && <p className="muted">Loading…</p>}
      {about && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <textarea
            aria-label="About you"
            className="playbook-edit prose"
            value={draft}
            maxLength={about.limit}
            onChange={(e) => setDraft(e.target.value)}
            disabled={busy}
          />
          <div className="buttons">
            <small className="muted">
              {draft.length} / {about.limit}
            </small>
            <button type="submit" disabled={busy || !changed}>
              Save
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
