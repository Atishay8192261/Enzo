import {
  type ConnectorsClient,
  commandWords,
  offerWords,
  POPULAR,
  type PopularConnector,
  readsOf,
  reasonOf,
  removedWords,
  signInEnded,
  signInToConnector,
  tipFor,
  toolsWord,
} from "@enzo/chat";
import type { Connector, ConnectorPreview, ConnectorSpec, ProviderConnection } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";
import { type SignInClient, SignInNotice, useSignIn } from "./SignIn.tsx";
import { blankTab, SignInLink, sendTo } from "./SignInTab.tsx";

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
 * The accounts the reference app lists beside its services (ADR 0109), each with its own sign-in, right here
 * (ADR 0130). Signing out is in Settings > Accounts.
 * Microsoft 365 and Slack are not here: Enzo cannot connect them yet.
 */
export const ACCOUNT_ROWS = [
  { provider: "google", label: "Google", what: "Gmail, Calendar, Drive" },
  { provider: "github", label: "GitHub", what: "repositories, issues, pull requests" },
] as const;

export type ConnectionsTab = "connected" | "suggested";

/** Opens on Connected when anything is, else on Suggested, where a first one is added. */
export function firstTab(connectors: Connector[], accounts: ProviderConnection[]): ConnectionsTab {
  const account = ACCOUNT_ROWS.some(
    (r) => accounts.find((a) => a.provider === r.provider)?.connected,
  );
  return connectors.length > 0 || account ? "connected" : "suggested";
}

const NONE: ProviderConnection[] = [];
const CANCELLED = "Sign-in cancelled. Nothing was added.";

const STATE: Record<Connector["state"], string> = {
  working: "working",
  stopped: "stopped",
  failed: "not working",
  checking: "checking…",
};

/**
 * Connectors you add (ADR 0062): an MCP server by its URL or a command on this computer, with a
 * key that goes only to the vault. Enzo connects and shows its tools first; nothing is added
 * until the user says so.
 */
export function Connectors({
  client,
  onOpenAccounts,
  onGoogleSetup,
  onAccounts,
}: {
  client: ConnectorsClient & SignInClient;
  /** Open Settings > Accounts, to check or sign out of Google and GitHub, which show as rows here
   * too (ADR 0109). Without it they don't. */
  onOpenAccounts?: () => void;
  /** This Enzo has no Google sign-in app: opens the steps to make one. */
  onGoogleSetup?: () => void;
  /** Google or GitHub was connected here. */
  onAccounts?: () => void;
}) {
  const [all, setAll] = useState<Connector[] | null>(null);
  /** The reference app's two tabs: what is connected, and what could be. Chosen once both lists are in. */
  const [tab, setTab] = useState<ConnectionsTab | null>(null);
  const [name, setName] = useState("");
  const [where, setWhere] = useState("");
  const [key, setKey] = useState("");
  const [keyGoes, setKeyGoes] = useState("");
  /** Sign in to the server (ADR 0098) instead of pasting a key. */
  const [signIn, setSignIn] = useState(false);
  /** The sign-in's link while the user finishes it in a browser, and the finished attempt. */
  const [link, setLink] = useState<string | null>(null);
  const [loginId, setLoginId] = useState<string | null>(null);
  /** Aborted by Cancel: the sign-in ends in Enzo too, and its tab closes. */
  const stop = useRef<AbortController | null>(null);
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
  const account = useSignIn(client, {
    onChange: onAccounts,
    onSignedIn: (_, text) => {
      setDone(text);
      setTab("connected"); // where it now shows
    },
    onGoogleSetup: () => onGoogleSetup?.(),
  });
  // A boolean, not the callback: App passes a new arrow on every render, which must not reload.
  const canOpenAccounts = onOpenAccounts !== undefined;
  const readAccounts = account.refresh;
  useEffect(() => {
    if (canOpenAccounts) void readAccounts();
  }, [readAccounts, canOpenAccounts]);
  /** Accounts (Google, GitHub): null until read, [] when they can't be: the rows are extras. */
  const accounts = account.rows ?? (account.unread || !canOpenAccounts ? NONE : null);
  useEffect(() => {
    // A list that could not be read still lets the user pick a tab (its error is shown).
    if (tab === null && accounts !== null && (all !== null || error !== null))
      setTab((now) => now ?? firstTab(all ?? [], accounts)); // never over a click
  }, [tab, all, accounts, error]);
  const connectedAccount = (provider: string) =>
    accounts?.find((a) => a.provider === provider && a.connected) ?? null;
  const accountRows = (connected: boolean) =>
    onOpenAccounts
      ? ACCOUNT_ROWS.filter((r) => (connectedAccount(r.provider) !== null) === connected)
      : [];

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
  /** Sign in to a server in `tab` (opened in the click) and wait; the link is there to copy too.
   * Null: the user cancelled. */
  const waitForSignIn = async (
    tab: Window | null,
    start: () => ReturnType<ConnectorsClient["startConnectorSignIn"]>,
  ) => {
    let sent = false;
    const waiting = new AbortController();
    stop.current = waiting;
    const result = await signInToConnector(client, start, {
      signal: waiting.signal,
      open: (url) => {
        sendTo(tab, url);
        sent = true;
      },
      waiting: setLink,
    });
    setLink(null);
    const cancelled = !result.ok && result.cancelled;
    if (!sent || cancelled) tab?.close(); // it never got a page to show, or no longer
    if (cancelled) return null;
    if (!result.ok) throw new Error(result.text);
    return result;
  };
  /** One click: the service's own server, added as soon as the user signed in (ADR 0120). */
  const connectPopular = (p: PopularConnector) => {
    const tab = blankTab();
    setName(p.name);
    setWhere(p.url);
    setSignIn(true);
    void act(async () => {
      const signed = await waitForSignIn(tab, () =>
        client.startConnectorSignIn({ name: p.name, url: p.url, sign_in: true }, { add: true }),
      );
      if (!signed) {
        setName(""); // not left behind in "Add your own"
        setWhere("");
        setSignIn(false);
        return CANCELLED;
      }
      if (signed.added) {
        setName("");
        setWhere("");
        setSignIn(false);
        load();
        setTab("connected"); // where the new one now shows
        return signed.added.text;
      }
      setLoginId(signed.loginId);
      setPreview(signed.preview);
      return null;
    });
  };
  const added = (p: PopularConnector) =>
    all?.some((c) => c.name === p.name || c.where === p.url) ?? false;
  const check = (e: FormEvent) => {
    e.preventDefault();
    const tab = signIn ? blankTab() : null;
    void act(async () => {
      if (signIn) {
        const signed = await waitForSignIn(tab, () => client.startConnectorSignIn(spec()));
        if (!signed) return CANCELLED;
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
      setTab("connected"); // where the new one now shows
      return `Added ${added.label}: ${toolsWord(added.tools.length)}. Anything that changes something asks you first.`;
    });
  const cancel = () => {
    if (loginId) client.cancelConnectorSignIn(loginId).catch(() => {}); // else it ends by itself
    setPreview(null);
    setLoginId(null);
    setKey("");
    setDone("Not added. Nothing was saved.");
  };

  return (
    <section className="settings connectors" aria-label="Connectors">
      <h2>Connectors</h2>
      <p className="muted">
        Connect a service in one click, or add your own. Enzo asks before it changes anything.
      </p>
      {error && <p role="alert">{error}</p>}
      {done && <p role="status">{done}</p>}
      {link && (
        <p role="status">
          Finish the sign-in in the new tab; this page goes on by itself. No tab? Paste this link
          into a browser on the computer running Enzo:
          <SignInLink url={link} label="Connector sign-in link" />
          {tipFor(where.trim())}{" "}
          <button type="button" onClick={() => stop.current?.abort()}>
            Cancel
          </button>
        </p>
      )}
      <fieldset className="modes connection-tabs" aria-label="Show">
        <button
          type="button"
          aria-pressed={tab === "connected"}
          onClick={() => setTab("connected")}
        >
          Connected
        </button>
        <button
          type="button"
          aria-pressed={tab === "suggested"}
          onClick={() => setTab("suggested")}
        >
          Suggested
        </button>
      </fieldset>
      {tab === null && !error && <p className="muted">Loading connections…</p>}
      {tab === "connected" && accountRows(true).length > 0 && (
        <ul className="connector-list" aria-label="Connected accounts">
          {accountRows(true).map((r) => (
            <li key={r.provider} className="popular-connector">
              <BrandMark name={r.provider} label={r.label} />
              <span className="connector-name">
                <strong>{r.label}</strong>
                <span className="muted connector-sub">
                  {connectedAccount(r.provider)?.label ?? r.what}
                </span>
              </span>
              <button
                type="button"
                aria-label={`Manage ${r.label} in Accounts`}
                onClick={onOpenAccounts}
              >
                Manage
              </button>
            </li>
          ))}
        </ul>
      )}
      {tab === "connected" && all?.length ? (
        <ul className="connector-list">
          {all.map((c) => (
            <li key={c.name} className="added-connector">
              <BrandMark name={c.name} label={c.label} />
              <div className="added-connector-text">
                <strong>{c.label}</strong>{" "}
                <span className={`state-word ${c.state}`}>{STATE[c.state]}</span>
                {c.state === "working" && (
                  <span className="muted"> · {toolsWord(c.tools.length)}</span>
                )}
                <div className="muted">{c.where}</div>
                {c.detail && (
                  <div role="note" className={c.state === "failed" ? undefined : "muted"}>
                    {c.detail}
                  </div>
                )}
              </div>
              {removing === c.name ? (
                <fieldset className="buttons confirm" aria-label={`Remove ${c.label}?`}>
                  <span>
                    {c.sign_in
                      ? "Remove it and sign out?"
                      : c.has_key
                        ? "Remove it and delete its key?"
                        : "Remove it?"}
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
                        return removedWords(c);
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
                    aria-label={
                      signInEnded(c) ? `Sign in to ${c.label} again` : `Check ${c.label} again`
                    }
                    disabled={busy}
                    onClick={() => {
                      // Only a sign-in that ended needs a new one: a service that was down doesn't.
                      const tab = signInEnded(c) ? blankTab() : null;
                      void act(async () => {
                        if (signInEnded(c)) {
                          const start = () => client.signInAgainConnector(c.name);
                          if (!(await waitForSignIn(tab, start))) return "Sign-in cancelled.";
                        }
                        const again = await client.recheckConnector(c.name);
                        load();
                        return again.state === "working" ? `${c.label} works.` : null;
                      });
                    }}
                  >
                    {signInEnded(c) ? "Sign in again" : "Check again"}
                  </button>
                  <button
                    type="button"
                    aria-label={`Remove ${c.label}`}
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
      {tab === "connected" && all?.length === 0 && accountRows(true).length === 0 && (
        <p className="muted">
          Nothing is connected yet.{" "}
          <button type="button" className="link" onClick={() => setTab("suggested")}>
            See suggestions
          </button>
        </p>
      )}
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
        tab === "suggested" && (
          <>
            {accountRows(false).length > 0 && (
              <ul className="connector-list popular" aria-label="Accounts">
                {accountRows(false).map((r) => (
                  <li key={r.provider} className="popular-connector">
                    <BrandMark name={r.provider} label={r.label} />
                    <span className="connector-name">
                      <strong>{r.label}</strong> <span className="muted">· {r.what}</span>
                    </span>
                    <button
                      type="button"
                      className="pill-step needs"
                      aria-label={`Connect ${r.label}`}
                      disabled={busy || account.busy !== null}
                      onClick={() => {
                        setDone(null);
                        account.signIn[r.provider]();
                      }}
                    >
                      Connect
                    </button>
                    {account.noticeFor === r.provider && <SignInNotice notice={account.notice} />}
                  </li>
                ))}
              </ul>
            )}
            {POPULAR.some((p) => !added(p)) && (
              <ul className="connector-list popular" aria-label="Popular connectors">
                {POPULAR.filter((p) => !added(p)).map((p) => (
                  <li key={p.name} className="popular-connector">
                    <BrandMark name={p.name} label={p.label} />
                    <span className="connector-name">
                      <strong>{p.label}</strong> <span className="muted">· {p.what}</span>
                      {p.tip && <span className="muted connector-sub">{p.tip}</span>}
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
            <h3 className="connector-own">Add your own</h3>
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
                placeholder="https://… or a command"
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
        )
      )}
    </section>
  );
}
