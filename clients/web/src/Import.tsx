import { type ImportClient, importedWords, reasonOf } from "@enzo/chat";
import type { ImportRow } from "@enzo/sdk";
import { useEffect, useState } from "react";

const SOURCES = ["ChatGPT", "Claude", "Gemini", "Another assistant"];

/** A row the user may never tick: a secret is never saved, and a paste never gives orders. */
const locked = (r: ImportRow) => r.mark === "secret" || r.mark === "instruction";

/**
 * Memories from another assistant (ADR 0064): the user asks it the prompt, pastes the answer, and
 * ticks what to keep. Enzo reads the paste in code (no model sees it); nothing is saved unticked.
 */
export function ImportMemories({ client }: { client: ImportClient }) {
  const [prompt, setPrompt] = useState<string | null>(null);
  const [source, setSource] = useState(SOURCES[0] ?? "ChatGPT");
  const [paste, setPaste] = useState("");
  const [rows, setRows] = useState<ImportRow[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    client
      .importPrompt()
      .then(setPrompt, (e: unknown) =>
        setError(`Couldn't load the words to ask with: ${reasonOf(e)}`),
      );
  }, [client]);

  const act = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      await work();
    } catch (e: unknown) {
      setError(reasonOf(e));
    } finally {
      setBusy(false);
    }
  };

  const read = () =>
    act(async () => {
      const found = await client.readImport(source, paste);
      setRows(found);
      setPicked(new Set(found.filter((r) => r.checked).map((r) => r.n)));
      if (found.length === 0)
        setDone("No facts found in that paste: one fact per line works best.");
    });

  const save = () =>
    act(async () => {
      const out = await client.saveImport(
        source,
        paste,
        [...picked].sort((a, b) => a - b),
      );
      const skipped = out.skipped.length ? ` Not saved: ${out.skipped.join("; ")}.` : "";
      setDone(`${importedWords(out)}${skipped}`);
      setRows(null);
      setPaste("");
    });

  const toggle = (n: number) =>
    setPicked((now) => {
      const next = new Set(now);
      if (!next.delete(n)) next.add(n);
      return next;
    });

  return (
    <section className="settings import" aria-label="Import memories">
      <h2>Bring your memories from another assistant</h2>
      <p className="muted">
        Ask ChatGPT, Claude or Gemini this, then paste its answer below. Enzo reads it itself (no AI
        sees it) and shows every line before anything is saved.
      </p>
      {prompt && (
        <div className="import-prompt">
          <pre className="import-text">{prompt}</pre>
          <button
            type="button"
            onClick={() =>
              void navigator.clipboard
                ?.writeText(prompt)
                .then(() => setDone("Copied. Paste it into the other assistant."))
                .catch(() => setError("Couldn't copy: select the text and copy it yourself."))
            }
          >
            Copy
          </button>
        </div>
      )}
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      {rows === null ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void read();
          }}
        >
          <select
            aria-label="From"
            value={source}
            onChange={(e) => setSource(e.target.value)}
            disabled={busy}
          >
            {SOURCES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <textarea
            aria-label="Their answer"
            className="playbook-edit"
            placeholder="Paste the other assistant's answer here"
            value={paste}
            onChange={(e) => setPaste(e.target.value)}
            disabled={busy}
          />
          <button type="submit" disabled={busy || !paste.trim()}>
            Read it
          </button>
        </form>
      ) : (
        <>
          <ul className="import-rows" aria-label="Lines to import">
            {rows.map((r) => (
              <li key={r.n} className={locked(r) ? "import-row locked" : "import-row"}>
                <label>
                  <input
                    type="checkbox"
                    checked={picked.has(r.n)}
                    disabled={busy || locked(r)}
                    onChange={() => toggle(r.n)}
                  />
                  <span>
                    {r.text}
                    {r.learned ? <small> ({r.learned})</small> : null}
                  </span>
                </label>
                {r.note && <small className="import-note muted">{r.note}</small>}
              </li>
            ))}
          </ul>
          <div className="buttons">
            <button type="button" disabled={busy || picked.size === 0} onClick={() => void save()}>
              Save {picked.size} ticked
            </button>
            <button type="button" className="ghost" disabled={busy} onClick={() => setRows(null)}>
              Back
            </button>
          </div>
        </>
      )}
    </section>
  );
}
