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
  // "own" is picked here before it is saved: the words come first.
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const shown = useCallback((p: Persona) => {
    setPersona(p);
    setName(p.name);
    setWords(p.words.text);
  }, []);
  useEffect(() => {
    client
      .persona()
      .then(shown, (e: unknown) => setError(`Couldn't load the persona: ${reasonOf(e)}`));
  }, [client, shown]);

  // A save refreshes only its own field's draft: the other field may hold unsaved typing.
  const act = async (
    run: () => Promise<Persona>,
    said: string,
    draft: (saved: Persona) => void = () => {},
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

  if (!persona) {
    return (
      <section className="settings persona" aria-label="Persona">
        <h2>Persona</h2>
        {error ? <p role="alert">{error}</p> : <p className="muted">Loading…</p>}
      </section>
    );
  }
  const own = writing || persona.preset === "own";
  const changed = words.trim() !== persona.words.text;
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
            () => client.choosePersona(name, persona.preset),
            name.trim() ? `${next} Enzo goes by ${name.trim()}.` : `${next} Back to Enzo.`,
            (p) => setName(p.name),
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
                void act(() => client.choosePersona(persona.name, p.id), `${p.label}. ${next}`);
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
                    () => client.savePersonaWords(words, persona.words.seen),
                    `Saved. ${next}`,
                    (p) => setWords(p.words.text),
                  )
                : true;
              if (saved && words.trim() && persona.preset !== "own") {
                await act(
                  () => client.choosePersona(persona.name, "own"),
                  `Your own words. ${next}`,
                );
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
