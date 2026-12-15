import { type ConnectorsClient, commandWords, readsOf, reasonOf } from "@enzo/chat";
import type { Connector, ConnectorPreview, ConnectorSpec } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useState } from "react";

/** The words typed for where the server is: a URL, or a command line (split at spaces;
 * quotes keep a path with spaces in one piece). Throws when a quote is never closed. */
export function specOf(name: string, where: string, keyGoes: string): ConnectorSpec {
  const words = commandWords(where);
  if (words === null) throw new Error(UNCLOSED);
  const [first = "", ...args] = words;
  const goes = keyGoes.trim();
  if (/^https?:\/\//.test(first)) {
    return { name: name.trim(), url: first, ...(goes ? { header: goes } : {}) };
  }
  return {
    name: name.trim(),
    command: first,
    ...(args.length ? { args } : {}),
    ...(goes ? { env: goes } : {}),
  };
}

export const UNCLOSED = "A quote is not closed: close it, or remove it.";

const STATE: Record<Connector["state"], string> = {
  working: "✓ working",
  stopped: "paused",
  failed: "not working",
  checking: "checking…",
};

/**
 * Connectors you add (ADR 0062): an MCP server by its URL or a command on this computer, with a
 * key that goes only to the vault. Enzo connects and shows its tools first; nothing is added
 * until the user says so.
 */
export function Connectors({ client }: { client: ConnectorsClient }) {
  const [all, setAll] = useState<Connector[] | null>(null);
  const [name, setName] = useState("");
  const [where, setWhere] = useState("");
  const [key, setKey] = useState("");
  const [keyGoes, setKeyGoes] = useState("");
  const [preview, setPreview] = useState<ConnectorPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(() => {
    client
      .connectors()
      .then(setAll, (e: unknown) => setError(`Couldn't load your connectors: ${reasonOf(e)}`));
  }, [client]);
  useEffect(load, [load]);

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

  const spec = () => specOf(name, where, keyGoes);
  const check = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      setPreview(await client.checkConnector(spec(), key.trim() || null));
      return null;
    });
  };
  const add = () =>
    act(async () => {
      if (!preview) return null;
      const added = await client.addConnector(spec(), key.trim() || null, readsOf(preview));
      setPreview(null);
      setKey(""); // out of the page as soon as it is saved
      setName("");
      setWhere("");
      setKeyGoes("");
      load();
      return `Added ${added.label}: ${added.tools.length} tools. Anything that changes something asks you first.`;
    });
  const cancel = () => {
    setPreview(null);
    setKey("");
    setDone("Not added. Nothing was saved.");
  };

  const changes = preview?.tools.filter((t) => t.changes).length ?? 0;
  return (
    <section className="settings connectors" aria-label="Connectors">
      <h2>Connectors</h2>
      <p className="muted">
        Add an MCP server (a team tool, a database, one on this computer) by its address or a
        command. Its key goes to the vault, never to a chat. Enzo asks before anything that changes
        something.
      </p>
      {error && <p role="alert">{error}</p>}
      {done && <p role="status">{done}</p>}
      {all?.length ? (
        <ul className="connector-list">
          {all.map((c) => (
            <li key={c.name}>
              <strong>{c.name}</strong> <span>{STATE[c.state]}</span>
              {c.state === "working" && <span className="muted"> · {c.tools.length} tools</span>}
              <div className="muted">{c.where}</div>
              {c.detail && <div role="note">{c.detail}</div>}
              <div className="buttons">
                <button
                  type="button"
                  aria-label={`Check ${c.name} again`}
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      const again = await client.recheckConnector(c.name);
                      load();
                      return again.state === "working" ? `${c.name} works.` : null;
                    })
                  }
                >
                  Check again
                </button>
                <button
                  type="button"
                  aria-label={`Remove ${c.name}`}
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      await client.removeConnector(c.name);
                      load();
                      return `Removed ${c.name}: its tools and its key are gone.`;
                    })
                  }
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {preview ? (
        <section className="connector-preview" aria-label="New connector">
          <p>
            {preview.label} offers {preview.tools.length} tools: {preview.tools.length - changes}{" "}
            only read, {changes} change things (Enzo asks you before each of those).
          </p>
          <ul>
            {preview.tools.map((t) => (
              <li key={t.name}>
                {t.changes ? "✎" : "·"} <code>{t.name}</code> {t.title}
              </li>
            ))}
          </ul>
          <div className="buttons">
            <button type="button" onClick={() => void add()} disabled={busy}>
              Add {preview.label}
            </button>
            <button type="button" onClick={cancel} disabled={busy}>
              Cancel
            </button>
          </div>
        </section>
      ) : (
        <form onSubmit={check}>
          <input
            aria-label="Connector name"
            placeholder="name, e.g. notion"
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={busy}
          />
          <input
            aria-label="Address or command"
            placeholder="https://… or a command, e.g. npx -y some-mcp-server"
            value={where}
            onChange={(e) => setWhere(e.target.value)}
            disabled={busy}
          />
          <input
            type="password"
            aria-label="Key (optional)"
            placeholder="key, if it needs one (optional)"
            autoComplete="off"
            spellCheck={false}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            disabled={busy}
          />
          <input
            aria-label="Where the key goes (optional)"
            placeholder="header or variable for the key (optional)"
            value={keyGoes}
            onChange={(e) => setKeyGoes(e.target.value)}
            disabled={busy}
          />
          <button type="submit" disabled={busy || !name.trim() || !where.trim()}>
            Check
          </button>
        </form>
      )}
    </section>
  );
}
