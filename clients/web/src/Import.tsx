import { type ImportClient, importedWords, type MemoryClient, reasonOf } from "@enzo/chat";
import type { ImportRow, Remembered } from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Shell.tsx";

const SOURCES = ["ChatGPT", "Claude", "Gemini", "Another assistant"];

/** A row the user may never tick: a secret is never saved, and a paste never gives orders. */
const locked = (r: ImportRow) => r.mark === "secret" || r.mark === "instruction";

/**
 * Keep sensitive topics out of memory (ADR 0089): health, religion or beliefs, politics, sexuality
 * and money owed. Off until the user turns it on; what they type themselves is always kept.
 */
export function SensitiveTopics({ client }: { client: ImportClient }) {
  const [state, setState] = useState<{ on: boolean; words: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    client.sensitiveTopics().then(setState, (e: unknown) => {
      setError(`Couldn't load this setting: ${reasonOf(e)}`);
    });
  }, [client]);

  const change = (on: boolean) => {
    setError(null);
    client.setSensitiveTopics(on).then(setState, (e: unknown) => setError(reasonOf(e)));
  };

  return (
    <section className="settings sensitive" aria-label="Sensitive topics">
      <h2>Sensitive topics</h2>
      <label>
        <input
          type="checkbox"
          checked={state?.on ?? false}
          disabled={state === null}
          onChange={(e) => change(e.target.checked)}
        />{" "}
        Keep sensitive topics out of memory
      </label>
      <p className="muted">
        Health, religion or beliefs, politics, sexuality and money owed. Enzo won't remember them
        while this is on. Anything you write in Memory.md yourself is still kept.
      </p>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

/** The safe answer, focused as the question opens: a stray Enter or Space keeps the memory. The
 * same answer, in the same place, as Delete forever in Deleted chats. */
function Keep({ onKeep }: { onKeep: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => button.current?.focus(), []);
  return (
    <button type="button" ref={button} onClick={onKeep}>
      Keep
    </button>
  );
}

/**
 * What Enzo remembers, one row each like Scheduled tasks: the memory and where it came from on the
 * left, quiet actions on the right. "Don't bring up" keeps it but stops Enzo mentioning it unasked
 * (ADR 0094). Delete asks first, as Deleted chats does (red Delete, Keep focused, Escape keeps),
 * then forgets it the way `/forget` does: out of the list, out of Memory.md and out of search, with
 * every older version of it. The keyboard never loses its place: Keep goes back to the trash
 * button, and a delete moves on to the next memory (or the heading when none is left).
 */
export function RememberedList({
  client,
}: {
  client: Pick<MemoryClient, "memories" | "setMemoryQuiet" | "setMemoryAlways" | "forgetMemory">;
}) {
  const [items, setItems] = useState<Remembered[] | null>(null);
  const [asking, setAsking] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** Taken off "always in mind" while this list is open: the button stays, to put one back. */
  const [off, setOff] = useState<ReadonlySet<number>>(new Set());
  const trash = useRef(new Map<number, HTMLButtonElement>());
  const heading = useRef<HTMLHeadingElement>(null);
  const focusNext = useRef<number | "heading" | null>(null);

  useEffect(() => {
    client.memories().then(
      (list) => setItems(list.memories),
      (e: unknown) => setError(`Couldn't load your memories: ${reasonOf(e)}`),
    );
  }, [client]);

  // After Keep or a delete, once the row is drawn again: put the focus where it was asked to go.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs after each change to the rows
  useEffect(() => {
    const target = focusNext.current;
    if (target === null) return;
    focusNext.current = null;
    if (target === "heading") heading.current?.focus();
    else trash.current.get(target)?.focus();
  }, [items, asking]);

  const change = (m: Remembered) => save(client.setMemoryQuiet(m.id, !m.quiet));

  const keepInMind = (m: Remembered) => {
    if (m.always) setOff((all) => new Set(all).add(m.id));
    save(client.setMemoryAlways(m.id, !m.always));
  };

  const save = (saving: Promise<Remembered>) => {
    setError(null);
    setSaid(null);
    saving.then(
      (saved) => setItems((all) => all?.map((x) => (x.id === saved.id ? saved : x)) ?? null),
      (e: unknown) => setError(reasonOf(e)),
    );
  };

  const keep = (m: Remembered) => {
    focusNext.current = m.id;
    setAsking(null);
  };

  const remove = (m: Remembered) => {
    setError(null);
    setSaid(null);
    setBusy(true);
    client.forgetMemory(m.id).then(
      () => {
        // From the list as it is now, not as it was when Delete was pressed: a "Don't bring up"
        // change made while the delete ran must stay.
        setItems((prev) => {
          const all = prev ?? [];
          const at = all.findIndex((x) => x.id === m.id);
          const next = at < 0 ? undefined : (all[at + 1] ?? all[at - 1]);
          focusNext.current = next ? next.id : "heading";
          return all.filter((x) => x.id !== m.id);
        });
        setAsking(null);
        setBusy(false);
        setSaid("Deleted.");
      },
      (e: unknown) => {
        setBusy(false);
        setError(`Couldn't delete it: ${reasonOf(e)}`);
      },
    );
  };

  return (
    <section className="settings remembered" aria-label="What Enzo remembers">
      <h2 ref={heading} tabIndex={-1}>
        What Enzo remembers
      </h2>
      <p className="muted">
        “Don't bring up” keeps a memory but stops Enzo mentioning it unasked. It still answers when
        you ask about it.
      </p>
      {items?.some((m) => m.always || off.has(m.id)) && (
        <p className="muted">
          “Always in mind” goes with every message, like an allergy. “Not always” sends one only
          when you talk about it.
        </p>
      )}
      {items?.length === 0 && <p className="muted">Nothing yet.</p>}
      {items && items.length > 0 && (
        <ul className="mem-list">
          {items.map((m) => (
            <li key={m.id} className={m.quiet ? "mem-item quiet" : "mem-item"}>
              <span className="mem-text">
                <span>{m.about ? `${m.about}: ${m.text}` : m.text}</span>
                <small>
                  {m.source}
                  {m.quiet && (
                    <>
                      {" · "}
                      <span className="mem-quiet">quiet</span>
                    </>
                  )}
                  {m.always && (
                    <>
                      {" · "}
                      <span className="mem-always">always in mind</span>
                    </>
                  )}
                </small>
              </span>
              {asking === m.id ? (
                <fieldset
                  className="buttons confirm mem-ask"
                  aria-label={`Delete ${m.text}?`}
                  onKeyDown={(e) => {
                    if (e.key !== "Escape") return;
                    e.stopPropagation();
                    keep(m);
                  }}
                >
                  <span>
                    Delete it for good?
                    {m.conversation_id !== null && " The chat it came from stays."} Enzo's past
                    replies keep their own words.
                  </span>
                  <button
                    type="button"
                    className="danger"
                    disabled={busy}
                    onClick={() => remove(m)}
                  >
                    Delete
                  </button>
                  <Keep onKeep={() => keep(m)} />
                </fieldset>
              ) : (
                <span className="mem-actions">
                  {(m.always || off.has(m.id)) && (
                    <button
                      type="button"
                      className="ghost mem-toggle"
                      onClick={() => keepInMind(m)}
                    >
                      {m.always ? "Not always" : "Always"}
                    </button>
                  )}
                  <button type="button" className="ghost mem-toggle" onClick={() => change(m)}>
                    {m.quiet ? "May bring up" : "Don't bring up"}
                  </button>
                  <button
                    type="button"
                    className="round ghost"
                    aria-label={`Delete ${m.text}`}
                    title="Delete"
                    ref={(el) => {
                      if (el) trash.current.set(m.id, el);
                      else trash.current.delete(m.id);
                    }}
                    onClick={() => {
                      setSaid(null);
                      setError(null);
                      setAsking(m.id);
                    }}
                  >
                    <Icon name="trash" />
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {said && (
        <p className="muted" role="status">
          {said}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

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
            className="playbook-edit prose"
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
