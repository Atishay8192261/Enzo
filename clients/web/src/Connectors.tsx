import {
  type ConnectorsClient,
  commandWords,
  offerWords,
  readsOf,
  reasonOf,
  signInToConnector,
  toolsWord,
} from "@enzo/chat";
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

/**
 * Popular services that sign in with one click (#230 D13, ADR 0098): each runs its own hosted MCP
 * server with dynamic client registration, so Connect is the whole setup. Slack, Asana and Home
 * Assistant need a client registered by hand, which Enzo does not do yet.
 */
export const POPULAR = [
  {
    name: "notion",
    label: "Notion",
    url: "https://mcp.notion.com/mcp",
    what: "pages and databases",
  },
  {
    name: "linear",
    label: "Linear",
    url: "https://mcp.linear.app/mcp",
    what: "issues and projects",
  },
  {
    name: "atlassian",
    label: "Atlassian",
    url: "https://mcp.atlassian.com/v2/mcp",
    what: "Jira and Confluence",
  },
  {
    name: "sentry",
    label: "Sentry",
    url: "https://mcp.sentry.dev/mcp",
    what: "errors in your apps",
  },
] as const;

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
  /** Sign in to the server (ADR 0098) instead of pasting a key. */
  const [signIn, setSignIn] = useState(false);
  /** The sign-in's link while the user finishes it in a browser, and the finished attempt. */
  const [link, setLink] = useState<string | null>(null);
  const [loginId, setLoginId] = useState<string | null>(null);
  const [preview, setPreview] = useState<ConnectorPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  /** The server whose Remove was pressed: it asks first, since its key goes with it. */
  const [removing, setRemoving] = useState<string | null>(null);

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

  const spec = () =>
    signIn ? { ...specOf(name, where, ""), sign_in: true } : specOf(name, where, keyGoes);
  /** Wait for a sign-in the user finishes in their own browser: the link is shown to copy. */
  const waitForSignIn = async (
    start: () => ReturnType<ConnectorsClient["startConnectorSignIn"]>,
  ) => {
    const result = await signInToConnector(client, start, { waiting: setLink });
    setLink(null);
    if (!result.ok) throw new Error(result.text);
    return result;
  };
  /** One click: the service's own server, signed in to, then the same preview as typing it. */
  const connectPopular = (p: (typeof POPULAR)[number]) => {
    setName(p.name);
    setWhere(p.url);
    setSignIn(true);
    void act(async () => {
      const signed = await waitForSignIn(() =>
        client.startConnectorSignIn({ name: p.name, url: p.url, sign_in: true }),
      );
      setLoginId(signed.loginId);
      setPreview(signed.preview);
      return null;
    });
  };
  const added = (p: (typeof POPULAR)[number]) =>
    all?.some((c) => c.name === p.name || c.where === p.url) ?? false;
  const check = (e: FormEvent) => {
    e.preventDefault();
    void act(async () => {
      if (signIn) {
        const signed = await waitForSignIn(() => client.startConnectorSignIn(spec()));
        setLoginId(signed.loginId);
        setPreview(signed.preview);
        return null;
      }
      setPreview(await client.checkConnector(spec(), key.trim() || null));
      return null;
    });
  };
  const add = () =>
    act(async () => {
      if (!preview) return null;
      const given = signIn && loginId ? { ...spec(), login_id: loginId } : spec();
      const added = await client.addConnector(given, key.trim() || null, readsOf(preview));
      setPreview(null);
      setLoginId(null);
      setKey(""); // out of the page as soon as it is saved
      setName("");
      setWhere("");
      setKeyGoes("");
      load();
      return `Added ${added.label}: ${toolsWord(added.tools.length)}. Anything that changes something asks you first.`;
    });
  const cancel = () => {
    setPreview(null);
    setLoginId(null);
    setKey("");
    setDone("Not added. Nothing was saved.");
  };

  return (
    <section className="settings connectors" aria-label="Connectors">
      <h2>Connectors</h2>
      <p className="muted">
        Connect a popular service in one click, or add an MCP server (a team tool, a database, one
        on this computer) by its address or a command. Its key goes to the vault, never to a chat.
        Enzo asks before anything that changes something.
      </p>
      {error && <p role="alert">{error}</p>}
      {done && <p role="status">{done}</p>}
      {link && (
        <p role="status">
          Copy this link into a regular browser on the computer running Enzo and finish signing in
          there; this page goes on by itself:
          <br />
          <code>{link}</code>
        </p>
      )}
      {all?.length ? (
        <ul className="connector-list">
          {all.map((c) => (
            <li key={c.name}>
              <strong>{c.name}</strong> <span>{STATE[c.state]}</span>
              {c.state === "working" && (
                <span className="muted"> · {toolsWord(c.tools.length)}</span>
              )}
              <div className="muted">{c.where}</div>
              {c.detail && <div role="note">{c.detail}</div>}
              {removing === c.name ? (
                <fieldset className="buttons confirm" aria-label={`Remove ${c.name}?`}>
                  <span>
                    {c.has_key || c.sign_in ? "Remove it and delete its key?" : "Remove it?"}
                  </span>
                  <button
                    type="button"
                    className="danger"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        await client.removeConnector(c.name);
                        setRemoving(null);
                        load();
                        return `Removed ${c.name}: its tools${c.has_key ? " and its key" : ""} are gone.`;
                      })
                    }
                  >
                    Remove
                  </button>
                  <button type="button" disabled={busy} onClick={() => setRemoving(null)}>
                    Keep
                  </button>
                </fieldset>
              ) : (
                <div className="buttons">
                  <button
                    type="button"
                    aria-label={`Check ${c.name} again`}
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        // A signed-in server checks by signing in again (ADR 0098).
                        if (c.sign_in)
                          await waitForSignIn(() => client.signInAgainConnector(c.name));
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
                    onClick={() => setRemoving(c.name)}
                  >
                    Remove
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {preview ? (
        <section className="connector-preview" aria-label="New connector">
          <p>{offerWords(preview)}</p>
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
        <>
          {POPULAR.some((p) => !added(p)) && (
            <ul className="connector-list popular" aria-label="Popular connectors">
              {POPULAR.filter((p) => !added(p)).map((p) => (
                <li key={p.name} className="popular-connector">
                  <span>
                    <strong>{p.label}</strong> <span className="muted">· {p.what}</span>
                  </span>
                  <button
                    type="button"
                    className="pill-step needs"
                    aria-label={`Connect ${p.label}`}
                    disabled={busy}
                    onClick={() => connectPopular(p)}
                  >
                    Connect
                  </button>
                </li>
              ))}
            </ul>
          )}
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
            <label>
              <input
                type="checkbox"
                checked={signIn}
                onChange={(e) => setSignIn(e.target.checked)}
                disabled={busy || !/^https?:\/\//.test(where.trim())}
              />{" "}
              Sign in to it instead of using a key
            </label>
            {!signIn && (
              <>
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
              </>
            )}
            <button type="submit" disabled={busy || !name.trim() || !where.trim()}>
              {signIn ? "Sign in" : "Check"}
            </button>
          </form>
        </>
      )}
    </section>
  );
}
