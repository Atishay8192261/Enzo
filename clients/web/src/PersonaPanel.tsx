import { type PersonaClient, reasonOf } from "@enzo/chat";
import type { Persona } from "@enzo/sdk";
import { useCallback, useEffect, useState } from "react";

/**
 * Persona (ADR 0081), in the Look panel: the name the user calls Enzo and its character, a
 * preset or their own words. Used from the next message; it never turns off approvals.
 */
export function PersonaPanel({
  client,
  onChange,
}: {
  client: PersonaClient;
  /** The saved persona, so the top bar shows the new name. */
  onChange: (persona: Persona) => void;
}) {
  const [persona, setPersona] = useState<Persona | null>(null);
  const [name, setName] = useState("");
  const [words, setWords] = useState("");
  // The saved words the draft started from: a save sends its `seen`, so a newer change made
  // elsewhere is refused (409), never overwritten.
  const [base, setBase] = useState<Persona["words"] | null>(null);
  // "own" is picked here before it is saved: the words come first.
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const shown = useCallback((p: Persona) => {
    setPersona(p);
    setName(p.name);
    setWords(p.words.text);
    setBase(p.words);
  }, []);
  useEffect(() => {
    client
      .persona()
      .then(shown, (e: unknown) => setError(`Couldn't load the persona: ${reasonOf(e)}`));
  }, [client, shown]);

  // A save refreshes only its own field's draft: the other field may hold unsaved typing. The
  // words follow a newer save made elsewhere only while they hold no typing of their own.
  const clean = base !== null && words.trim() === base.text;
  const follow = (saved: Persona) => {
    if (!clean) return;
    setWords(saved.words.text);
    setBase(saved.words);
  };
  const act = async (
    run: () => Promise<Persona>,
    said: string,
    draft: (saved: Persona) => void = follow,
  ) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const saved = await run();
      setPersona(saved);
      draft(saved);
      onChange(saved);
      setDone(said);
      return true;
    } catch (e: unknown) {
      setError(reasonOf(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (!persona || !base) {
    return (
      <section className="settings persona" aria-label="Persona">
        <h2>Persona</h2>
        {error ? <p role="alert">{error}</p> : <p className="muted">Loading…</p>}
      </section>
    );
  }
  const own = writing || persona.preset === "own";
  const changed = !clean;
  const next = "From your next message.";
  return (
    <section className="settings persona" aria-label="Persona">
      <h2>Persona</h2>
      <p className="muted">
        How Enzo sounds, and what you call it. It never changes what Enzo may do: approvals stay.
      </p>
      {persona.problem && <p role="alert">Not used: {persona.problem}.</p>}
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      <form
        className="persona-name"
        onSubmit={(e) => {
          e.preventDefault();
          void act(
            () => client.choosePersona({ name }),
            name.trim() ? `${next} Enzo goes by ${name.trim()}.` : `${next} Back to Enzo.`,
            (p) => {
              setName(p.name);
              follow(p);
            },
          );
        }}
      >
        <label className="name-label">
          Name
          <input
            className="name-field"
            value={name}
            maxLength={persona.name_limit}
            placeholder="Enzo"
            onChange={(e) => setName(e.target.value)}
            disabled={busy}
          />
        </label>
        <button type="submit" disabled={busy || name.trim() === persona.name}>
          Save name
        </button>
      </form>
      <fieldset className="presets" aria-label="Character">
        {persona.presets.map((p) => (
          <label key={p.id} className="preset">
            <input
              type="radio"
              name="persona-preset"
              checked={p.id === "own" ? own : !writing && persona.preset === p.id}
              disabled={busy}
              onChange={() => {
                if (p.id === "own") {
                  setWriting(true);
                  return;
                }
                setWriting(false);
                void act(() => client.choosePersona({ preset: p.id }), `${p.label}. ${next}`);
              }}
            />
            <b>{p.label}</b>
            <small className="preset-blurb">{p.blurb}</small>
          </label>
        ))}
      </fieldset>
      {own && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void (async () => {
              const saved = changed
                ? await act(
                    () => client.savePersonaWords(words, base.seen),
                    `Saved. ${next}`,
                    (p) => {
                      setWords(p.words.text);
                      setBase(p.words);
                    },
                  )
                : true;
              if (saved && words.trim() && persona.preset !== "own") {
                await act(() => client.choosePersona({ preset: "own" }), `Your own words. ${next}`);
              }
              if (saved) setWriting(false);
            })();
          }}
        >
          {persona.words.problem && <p role="alert">Not used: {persona.words.problem}.</p>}
          <textarea
            aria-label="Your own words"
            className="playbook-edit"
            value={words}
            maxLength={persona.words.limit}
            placeholder="e.g. Talk like a cheerful ship's cook: short sentences, the odd nautical word."
            onChange={(e) => setWords(e.target.value)}
            disabled={busy}
          />
          <div className="buttons">
            <small className="muted">
              {words.length} / {persona.words.limit}
            </small>
            <button
              type="submit"
              disabled={busy || (persona.preset === "own" ? !changed : !words.trim())}
            >
              {persona.preset === "own" ? "Save" : "Use these words"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
