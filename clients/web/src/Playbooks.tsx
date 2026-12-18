import { type PlaybooksClient, reasonOf } from "@enzo/chat";
import type { Playbook, PlaybookList, PlaybookText } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";

/** What a playbook is, in a line: whose it is and whether Enzo follows it. */
/**
 * A playbook's `when` is written for the model ("the user wants a table booked"). Shown to the
 * user, it reads as "When you want a table booked". Anything else is shown as written, with a
 * capital first letter.
 */
export function whenWords(when: string): string {
  const said = when.trim();
  if (!/^the user /i.test(said)) return said.charAt(0).toUpperCase() + said.slice(1);
  const you = said
    .replace(/^the user (wants|asks)\b/i, (_, verb: string) => `you ${verb.slice(0, -1)}`)
    .replace(/^the user /i, "you ")
    .replace(/\btheir own\b/g, "your own")
    .replace(/\bor types\b/g, "or type");
  return `When ${you}`;
}

function whose(p: Playbook): string {
  if (p.source === "built-in") return "Built in";
  return p.replaces_builtin ? "Yours · replaces the built-in one" : "Yours";
}

/**
 * The playbooks Enzo follows (ADR 0050): the user's own files over the built-in ones. Reading,
 * editing and deleting here is the user's own hand, like their editor or `/playbooks`: an edit is
 * saved only if the file loads and is still what they opened. Enzo itself changes a playbook only
 * through a card that shows the diff.
 */
export function Playbooks({ client }: { client: PlaybooksClient }) {
  const [list, setList] = useState<PlaybookList | null>(null);
  const [open, setOpen] = useState<PlaybookText | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setList(await client.playbooks());
    } catch (e: unknown) {
      setError(`Couldn't load your playbooks: ${reasonOf(e)}`);
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const act = async (work: () => Promise<string | null>) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone(await work());
    } catch (e: unknown) {
      setError(reasonOf(e));
    } finally {
      setBusy(false);
    }
  };

  const show = (name: string) =>
    act(async () => {
      setOpen(await client.playbook(name));
      setDraft(null);
      setAsking(false);
      return null;
    });

  const back = () => {
    setOpen(null);
    setDraft(null);
    setAsking(false);
    setLeaving(false);
    setError(null);
    setDone(null);
    void refresh();
  };

  if (open) {
    const title = open.title ?? open.name;
    const mine = open.source === "yours";
    return (
      <section className="settings playbooks" aria-label="Playbooks">
        <button
          type="button"
          className="ghost back"
          disabled={busy}
          // Typed words are never dropped without a yes.
          onClick={() => (draft !== null && draft !== open.text ? setLeaving(true) : back())}
        >
          ← All playbooks
        </button>
        {leaving && (
          <div className="buttons">
            <span>Discard your changes?</span>
            <button type="button" onClick={back}>
              Discard
            </button>
            <button type="button" onClick={() => setLeaving(false)}>
              Keep editing
            </button>
          </div>
        )}
        <h2>{title}</h2>
        <small className="muted">{open.location ?? whose(open)}</small>
        {open.problem && <p role="alert">Not followed: {open.problem}</p>}
        {done && <p role="status">{done}</p>}
        {error && <p role="alert">{error}</p>}
        {draft === null ? (
          <>
            <pre className="playbook-text">{open.text}</pre>
            {asking ? (
              <div className="buttons">
                <span>
                  {open.replaces_builtin
                    ? "Delete your copy and go back to the built-in one?"
                    : `Delete “${title}” for good?`}
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void act(async () => {
                      try {
                        // Only the file shown: one changed meanwhile is shown again, not deleted.
                        await client.deletePlaybook(open.name, open.seen);
                      } catch (e: unknown) {
                        setAsking(false);
                        setOpen(await client.playbook(open.name));
                        throw e;
                      }
                      if (open.replaces_builtin) {
                        setOpen(await client.playbook(open.name));
                        setAsking(false);
                        return "Deleted your copy: Enzo follows the built-in one again.";
                      }
                      back();
                      return `Deleted “${title}”.`;
                    })
                  }
                >
                  Delete
                </button>
                <button type="button" disabled={busy} onClick={() => setAsking(false)}>
                  Keep it
                </button>
              </div>
            ) : (
              <div className="buttons">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setDone(null);
                    setDraft(open.text);
                  }}
                >
                  {mine ? "Edit" : "Edit a copy"}
                </button>
                {mine && (
                  <button type="button" disabled={busy} onClick={() => setAsking(true)}>
                    Delete
                  </button>
                )}
              </div>
            )}
          </>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                setOpen(await client.savePlaybook(open.name, draft, open.seen));
                setDraft(null);
                return "Saved. Enzo follows it from your next message.";
              });
            }}
          >
            {!mine && (
              <p className="muted">Saving makes your own copy; the built-in one stays as it is.</p>
            )}
            <textarea
              aria-label={`The playbook “${title}”`}
              className="playbook-edit"
              spellCheck={false}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              disabled={busy}
            />
            <div className="buttons">
              <button type="submit" disabled={busy || !draft.trim()}>
                Save
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setDraft(null);
                  setError(null);
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </section>
    );
  }

  const mine = list?.playbooks.filter((p) => p.source === "yours") ?? [];
  const builtIn = list?.playbooks.filter((p) => p.source === "built-in") ?? [];
  const row = (p: Playbook) => (
    <li key={p.name} className="project">
      <div>
        <strong>{p.title ?? p.name}</strong>
        <small>
          {p.problem ? `Not followed: ${p.problem}` : p.when ? whenWords(p.when) : whose(p)}
        </small>
      </div>
      <button
        type="button"
        disabled={busy}
        aria-label={`Open ${p.title ?? p.name}`}
        onClick={() => void show(p.name)}
      >
        Open
      </button>
    </li>
  );
  return (
    <section className="settings playbooks" aria-label="Playbooks">
      <h2>Playbooks</h2>
      <p className="muted">
        The steps Enzo follows for kinds of tasks. Yours replace the built-in ones of the same name,
        and Enzo offers to save one when you ask for the same thing again and again.
      </p>
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      {list === null && !error && <p className="muted">Loading…</p>}
      {list && (
        <>
          <h3>Yours</h3>
          {mine.length === 0 ? (
            <p className="muted">None yet: they live in {list.folder}.</p>
          ) : (
            <ul className="project-list">{mine.map(row)}</ul>
          )}
          <h3>Built in</h3>
          <ul className="project-list">{builtIn.map(row)}</ul>
        </>
      )}
    </section>
  );
}
