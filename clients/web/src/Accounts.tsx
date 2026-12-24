import {
  type AccountsClient,
  CHATGPT_USAGE_URL,
  GITHUB_APPLICATIONS_URL,
  GITHUB_MANUAL,
  GOOGLE_PERMISSIONS_URL,
  GOOGLE_UNREVIEWED,
  keyHelp,
  methodName,
  reasonOf,
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  signInWithTavily,
  TAVILY_ACCOUNT_URL,
  TAVILY_MANUAL,
} from "@enzo/chat";
import type { Disconnected, ProviderConnection } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";
import { GoogleSetup } from "./GoogleSetup.tsx";
import { blankTab, CopyButton, SignInLink, sendTo } from "./SignInTab.tsx";

interface Notice {
  text: string;
  error?: boolean;
  /** Device-flow code to enter on the provider's verification page. */
  code?: string;
  /** A link the notice points to, e.g. the sign-in page when no tab opened. */
  link?: { href: string; label: string };
  /** A local sign-in address to paste into a separate browser, not a navigation link. */
  googleSignInUrl?: string;
  /** While waiting for a sign-in: the user changed their mind. */
  cancel?: () => void;
  /** The word on that button, when "Cancel" would be wrong: the account is connected already. */
  cancelLabel?: string;
  /** GitHub's page can't come back to this Enzo: sign in by typing a code there instead. */
  useCode?: () => void;
}

/** How each company writes its own name. */
const NAMES: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  xai: "xAI",
  moonshot: "Moonshot",
  tavily: "Tavily",
  github: "GitHub",
  google: "Google",
  maps: "Google Maps",
};

/** A provider as people know it: "xAI", not "xai". */
const named = (provider: string) => NAMES[provider] ?? provider;

/** This browser runs on the computer running Enzo: a sign-in page can send it back there. */
const onThisComputer = () => ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);

/** How a connected account signs in, for the "Connected" pill's tooltip: "Google sign-in, ada@…". */
const connectedHow = (c: ProviderConnection) =>
  [methodName(c.method), c.label].filter(Boolean).join(", ");

/** The gateway's message puts a link on its last line: show it as a link. */
function withLink(text: string, label: string): Notice {
  const [words, ...rest] = text.split("\n");
  const href = rest.at(-1);
  return href?.startsWith("https://")
    ? { text: words ?? text, link: { href, label } }
    : { text, error: true };
}

const failure = (e: unknown): Notice => ({
  text: reasonOf(e),
  error: true,
});

/** Connect your own provider accounts. Keys go straight to the gateway's vault, never back. */
export function Accounts({
  client,
  onChange,
}: {
  client: AccountsClient;
  /** Called after an account action succeeds, so the app can reload which models are usable. */
  onChange?: () => void;
}) {
  const [rows, setRows] = useState<ProviderConnection[] | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  /** The account the notice is about: it shows in that account's card, where the user clicked. */
  const [noticeFor, setNoticeFor] = useState<string | null>(null);
  /** The account whose Disconnect or Sign out was pressed: it asks first. */
  const [leaving, setLeaving] = useState<string | null>(null);
  /** Why the list of accounts could not be read: said, never an endless "Loading". */
  const [unread, setUnread] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  /** Google asked for the user's own OAuth client: show the setup steps and where to paste it. */
  const [needsGoogleClient, setNeedsGoogleClient] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setRows(await client.connections());
      setUnread(null);
    } catch (e: unknown) {
      setUnread(reasonOf(e));
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const continueWithChatGPT = (newAccount = false) => {
    const tab = blankTab();
    const stop = new AbortController();
    void run("openai", async () => {
      const result = await signInWithChatGPT(client, {
        newAccount,
        signal: stop.signal,
        open: (url) => sendTo(tab, url),
        waiting: (url) =>
          setNotice({
            text: "Finish signing in with ChatGPT in the new tab.",
            link: { href: url, label: "Open the sign-in page" },
            cancel: () => stop.abort(),
          }),
      });
      if (result.cancelled) tab?.close();
      return result.ok
        ? {
            text: result.text,
            link: { href: result.usageUrl ?? CHATGPT_USAGE_URL, label: "Manage usage" },
          }
        : { text: result.text, error: !result.cancelled };
    });
  };

  /** Google's own sign-in page in a new tab. With no sign-in app yet, the setup steps show instead. */
  const continueWithGoogle = (row: ProviderConnection, clientFile?: string) => {
    const ready = clientFile !== undefined || row.sign_in_app != null;
    const tab = ready ? blankTab() : null;
    const stop = new AbortController();
    let sent = false;
    setNotice(null);
    void run("google", async () => {
      try {
        if (clientFile) await client.setGoogleClient(clientFile);
      } catch (e: unknown) {
        tab?.close();
        throw e;
      }
      const result = await signInWithGoogle(client, {
        signal: stop.signal,
        open: (url) => {
          sendTo(tab, url);
          sent = true;
        },
        waiting: (url) =>
          setNotice({
            text: [
              "Finish signing in with Google in the new tab.",
              ...(row.sign_in_app === "enzo" && !clientFile ? [GOOGLE_UNREVIEWED] : []),
              "No tab, or it opened inside another app? Paste this link into a regular browser on the computer running Enzo:",
            ].join(" "),
            googleSignInUrl: url,
            cancel: () => stop.abort(),
          }),
      });
      if (!sent || result.cancelled) tab?.close(); // it never got a page to show, or no longer
      if (result.cancelled) return { text: result.text };
      if (result.needsClient) {
        setNeedsGoogleClient(true);
        return withLink(result.text, "Full setup guide");
      }
      setNeedsGoogleClient(false);
      return result.ok
        ? { text: result.text }
        : {
            text: `${result.text} To retry in Accounts, choose Continue with Google.`,
            error: true,
          };
    });
  };

  /** Tavily's own sign-in page in a new tab. */
  const continueWithTavily = () => {
    const tab = blankTab();
    const stop = new AbortController();
    let sent = false;
    setNotice(null);
    void run("tavily", async () => {
      const result = await signInWithTavily(client, {
        signal: stop.signal,
        open: (url) => {
          sendTo(tab, url);
          sent = true;
        },
        waiting: (url) =>
          setNotice({
            text: "Finish signing in with Tavily in the new tab.",
            link: { href: url, label: "Open the sign-in page" },
            cancel: () => stop.abort(),
          }),
      });
      if (!sent || result.cancelled) tab?.close(); // it never got a page to show, or no longer
      return { text: result.text, error: !result.ok && !result.cancelled };
    });
  };

  /**
   * GitHub's own page in a new tab, which comes back to Enzo (ADR 0127). Where it can't, a code and
   * a link: the user chooses which browser opens it.
   */
  const continueWithGitHub = (row: ProviderConnection) => {
    const oneClick = row.one_click === true && onThisComputer();
    const tab = oneClick ? blankTab() : null;
    setNotice({ text: "Starting GitHub sign-in…" });
    void run("github", () => signInToGitHub(tab, !oneClick));
  };

  const signInToGitHub = async (tab: Window | null, code: boolean): Promise<Notice> => {
    const stop = new AbortController();
    let sent = false;
    let useCode = false;
    let page = false;
    const result = await signInWithGitHub(client, {
      signal: stop.signal,
      code,
      ...(code
        ? {}
        : {
            open: (url: string) => {
              if (!page) return; // a code after all: the user opens GitHub, once it is copied
              sendTo(tab, url);
              sent = true;
            },
          }),
      waiting: ({ url, user_code, verification_url }) => {
        page = Boolean(url);
        setNotice(
          url
            ? {
                text: "Finish signing in with GitHub in the new tab.",
                link: { href: url, label: "Open the sign-in page" },
                cancel: () => stop.abort(),
                useCode: () => {
                  useCode = true;
                  stop.abort();
                },
              }
            : {
                text: "Copy this code, open GitHub, and paste it there:",
                code: user_code,
                link: { href: verification_url, label: "Open GitHub" },
                cancel: () => stop.abort(),
              },
        );
      },
      choosing: (text, url) =>
        setNotice({
          text,
          link: { href: url, label: "Choose repositories" },
          cancel: () => stop.abort(),
          cancelLabel: "Not now",
        }),
    });
    // Once it is on GitHub's page the browser won't let Enzo close it; approving there does nothing.
    if (!sent) tab?.close();
    if (useCode && result.cancelled) return signInToGitHub(null, true);
    return {
      text: result.text,
      error: !result.ok && !result.cancelled,
      ...(result.repositoriesUrl
        ? { link: { href: result.repositoriesUrl, label: "Choose repositories" } }
        : {}),
    };
  };

  /** Back to Enzo's Google sign-in: the user's own client is forgotten, and a sign-in made with it. */
  const forgetGoogleSetup = () =>
    void run("google", async () => {
      await client.forgetGoogleClient();
      setNeedsGoogleClient(false);
      return { text: "Your Google setup was removed from this computer." };
    });

  const run = async (provider: string, action: () => Promise<Notice>) => {
    setBusy(provider);
    setNoticeFor(provider);
    try {
      setNotice(await action());
      onChange?.();
    } catch (e: unknown) {
      setNotice(failure(e));
    } finally {
      setBusy(null);
      await refresh();
    }
  };

  const noticeLine = notice && (
    <p role={notice.error ? "alert" : "status"}>
      {notice.text}
      {notice.code && (
        <>
          {" "}
          <code className="device-code">{notice.code}</code>{" "}
          <CopyButton text={notice.code} label="Copy code" />
        </>
      )}
      {notice.link && (
        <>
          {" "}
          <a href={notice.link.href} target="_blank" rel="noopener noreferrer">
            {notice.link.label}
          </a>
        </>
      )}
      {notice.googleSignInUrl && (
        <SignInLink url={notice.googleSignInUrl} label="Google sign-in link" />
      )}
      {notice.cancel && (
        <>
          {" "}
          <button type="button" onClick={notice.cancel}>
            {notice.cancelLabel ?? "Cancel"}
          </button>
        </>
      )}
      {notice.useCode && (
        <>
          {" "}
          <button type="button" className="link" onClick={notice.useCode}>
            Use a code instead
          </button>
        </>
      )}
    </p>
  );
  const inCard = rows?.some((r) => r.provider === noticeFor) ?? false;

  return (
    <section className="accounts" aria-label="Accounts">
      <h2>Your accounts</h2>
      <p className="muted">
        Sign in with ChatGPT, or paste an API key. Keys stay in your computer's vault.
      </p>
      {!inCard && noticeLine}
      {unread && <p role="alert">Couldn't load your accounts: {unread}</p>}
      {rows === null ? (
        !unread && <p role="status">Loading accounts…</p>
      ) : (
        <ul>
          {rows.map((c) => (
            <li key={c.provider} className={c.connected ? "account on" : "account"}>
              <div className="account-head">
                <BrandMark name={c.provider} label={named(c.provider)} />
                <strong>{named(c.provider)}</strong>
                <span className="pill state" title={c.connected ? connectedHow(c) : undefined}>
                  {c.connected ? "Connected" : "Not connected"}
                </span>
              </div>
              <small>{c.models.length > 0 ? c.models.join(", ") : c.purpose}</small>
              {c.methods.includes("github") && c.method !== "github" && (
                <button
                  type="button"
                  className="github"
                  disabled={busy !== null}
                  onClick={() => continueWithGitHub(c)}
                >
                  Continue with GitHub
                </button>
              )}
              {c.connected ? (
                <span className="account-state">
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() =>
                      void run(c.provider, async () => {
                        const r = await client.checkConnection(c.provider);
                        return r.ok
                          ? { text: `${named(c.provider)}: ${r.detail ?? "the connection works."}` }
                          : { text: `${named(c.provider)}: ${r.detail}`, error: true };
                      })
                    }
                  >
                    Check
                  </button>
                  {leaving === c.provider ? (
                    <fieldset className="confirm" aria-label={leaveQuestion(c)}>
                      <span>{leaveQuestion(c)}</span>{" "}
                      <button
                        type="button"
                        className="danger"
                        disabled={busy !== null}
                        onClick={() => {
                          setLeaving(null);
                          void run(c.provider, async () => {
                            return signedOut(c.provider, await client.disconnect(c.provider));
                          });
                        }}
                      >
                        {leaveVerb(c)}
                      </button>
                      <button type="button" onClick={() => setLeaving(null)}>
                        Keep
                      </button>
                    </fieldset>
                  ) : (
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => setLeaving(c.provider)}
                    >
                      {leaveVerb(c)}
                    </button>
                  )}
                </span>
              ) : c.methods.includes("google") ? (
                <button
                  type="button"
                  className="google"
                  disabled={busy !== null}
                  onClick={() => continueWithGoogle(c)}
                >
                  Continue with Google
                </button>
              ) : (
                <>
                  {c.methods.includes("chatgpt") && (
                    <button
                      type="button"
                      className="chatgpt"
                      disabled={busy !== null}
                      onClick={() => continueWithChatGPT()}
                    >
                      Continue with ChatGPT
                    </button>
                  )}
                  {c.methods.includes("tavily") && (
                    <button
                      type="button"
                      className="tavily"
                      disabled={busy !== null}
                      onClick={() => continueWithTavily()}
                    >
                      Continue with Tavily
                    </button>
                  )}
                  <KeyForm
                    provider={c.provider}
                    {...(c.provider === "github"
                      ? {
                          label: "GitHub personal access token",
                          placeholder: "Paste personal access token",
                        }
                      : {})}
                    disabled={busy !== null}
                    onSubmit={(key) =>
                      run(c.provider, async () => {
                        const out = await client.connect(c.provider, key);
                        if (!out.replaced) return { text: `Connected ${named(c.provider)}.` };
                        const ended = signedOut(c.provider, out.replaced);
                        return { ...ended, text: `Connected ${named(c.provider)}. ${ended.text}` };
                      })
                    }
                  />
                  <GetAKey provider={c.provider} />
                </>
              )}
              {c.repositories_url && c.repositories_url !== notice?.link?.href && (
                <a href={c.repositories_url} target="_blank" rel="noopener noreferrer">
                  Choose repositories
                </a>
              )}
              {c.sign_in_app === "enzo" && !needsGoogleClient && (
                <button
                  type="button"
                  className="link"
                  disabled={busy !== null}
                  onClick={() => setNeedsGoogleClient(true)}
                >
                  Use your own Google setup
                </button>
              )}
              {c.sign_in_app === "yours" && !c.connected && (
                <button
                  type="button"
                  className="link"
                  disabled={busy !== null}
                  onClick={forgetGoogleSetup}
                >
                  Remove your own Google setup
                </button>
              )}
              {c.methods.includes("google") && needsGoogleClient && (
                <GoogleSetup
                  disabled={busy !== null}
                  onSubmit={async (found) => continueWithGoogle(c, found)}
                />
              )}
              {inCard && noticeFor === c.provider && noticeLine}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** A sign-in is signed out of; a key is disconnected. */
const leaveVerb = (c: ProviderConnection) =>
  c.method && c.method in SIGN_INS ? "Sign out" : "Disconnect";

/** What the confirm asks: "Sign out of ChatGPT?", "Disconnect Anthropic?". */
function leaveQuestion(c: ProviderConnection): string {
  if (c.method === "chatgpt") return "Sign out of ChatGPT?";
  if (c.method === "google") return "Sign out of Google?";
  if (c.method === "github") return "Sign out of GitHub?";
  if (c.method === "tavily") return "Sign out of Tavily?";
  return `Disconnect ${named(c.provider)}?`;
}

/** Who ends a sign-in, and where the user can end it by hand when that was not confirmed. */
const SIGN_INS: Record<
  string,
  { name: string; by: string; ended: string; manual: string; link: { href: string; label: string } }
> = {
  chatgpt: {
    name: "ChatGPT",
    by: "OpenAI",
    ended: "OpenAI ended the session.",
    manual: "To end it there, disconnect Enzo in ChatGPT Settings → Usage.",
    link: { href: CHATGPT_USAGE_URL, label: "ChatGPT Settings → Usage" },
  },
  google: {
    name: "Google",
    by: "Google",
    ended: "Google removed Enzo's access to Gmail and Calendar.",
    manual: "To be sure, remove Enzo in your Google Account.",
    link: { href: GOOGLE_PERMISSIONS_URL, label: "Google Account" },
  },
  github: {
    name: "GitHub",
    by: "GitHub",
    ended: "GitHub removed Enzo's access.",
    manual: GITHUB_MANUAL,
    link: { href: GITHUB_APPLICATIONS_URL, label: "GitHub Settings → Applications" },
  },
  tavily: {
    name: "Tavily",
    by: "Tavily",
    ended: "Tavily ended Enzo's access.",
    manual: TAVILY_MANUAL,
    link: { href: TAVILY_ACCOUNT_URL, label: "Your Tavily account" },
  },
};

/** Exactly what disconnecting did (#47): a key deleted here, or a sign-in ended (or not) there. */
export function signedOut(provider: string, out: Disconnected): Notice {
  if (out.method === null)
    return { text: `Already signed out: ${named(provider)} is not connected.` };
  const signIn = SIGN_INS[out.method];
  if (!signIn)
    return { text: `Disconnected ${named(provider)}. Its API key was deleted from this computer.` };
  const who = out.label ? ` (${out.label})` : "";
  if (out.remote_sign_out === "confirmed") {
    return { text: `Signed out of ${signIn.name}${who}. ${signIn.ended}` };
  }
  if (out.remote_sign_out === "already_ended") {
    return {
      text: `Signed out of ${signIn.name}${who}. ${signIn.by} said that sign-in had already ended.`,
    };
  }
  const why =
    out.remote_failure === "unavailable"
      ? `${signIn.by} could not be reached`
      : out.remote_failure === "refused"
        ? `${signIn.by} refused the request`
        : `Enzo had no way to ask ${signIn.by}`;
  return {
    text: `Signed out of ${signIn.name}${who} on this computer, but ${signIn.by} did not confirm the sign-in ended (${why}). ${signIn.manual}`,
    error: true,
    link: signIn.link,
  };
}

/** Why this account takes a key, where that is so, and the page that makes one. */
function GetAKey({ provider }: { provider: string }) {
  const help = keyHelp(provider);
  if (!help) return null;
  return (
    <small className="get-a-key">
      {help.why && `${help.why} `}
      <a href={help.page} target="_blank" rel="noopener noreferrer">
        Get a key
      </a>
    </small>
  );
}

function KeyForm({
  provider,
  label,
  placeholder = "Paste API key",
  disabled,
  onSubmit,
}: {
  provider: string;
  /** What is pasted, for screen readers; "<provider> API key" by default. */
  label?: string;
  placeholder?: string;
  disabled: boolean;
  onSubmit: (key: string) => Promise<void>;
}) {
  const [key, setKey] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = key.trim();
    setKey(""); // out of the page before the request even starts
    if (value) void onSubmit(value);
  };
  return (
    <form onSubmit={submit}>
      <input
        type="password"
        aria-label={label ?? `${provider} API key`}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        value={key}
        onChange={(e) => setKey(e.target.value)}
        disabled={disabled}
      />
      <button type="submit" disabled={disabled || !key.trim()}>
        Connect
      </button>
    </form>
  );
}
