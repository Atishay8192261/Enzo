import {
  type AccountsClient,
  CHATGPT_USAGE_URL,
  GITHUB_APPLICATIONS_URL,
  GITHUB_MANUAL,
  GOOGLE_PERMISSIONS_URL,
  keyHelp,
  methodName,
  signInWithTavily,
  TAVILY_ACCOUNT_URL,
  TAVILY_MANUAL,
} from "@enzo/chat";
import type { Disconnected, ProviderConnection } from "@enzo/sdk";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { BrandMark } from "./BrandMark.tsx";
import { GoogleSetup } from "./GoogleSetup.tsx";
import { type Notice, SignInNotice, useSignIn } from "./SignIn.tsx";
import { blankTab, sendTo } from "./SignInTab.tsx";

/** How each company writes its own name. */
const NAMES: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  xai: "xAI",
  moonshot: "Moonshot",
  gemini: "Gemini",
  tavily: "Tavily",
  github: "GitHub",
  google: "Google",
  maps: "Google Maps",
};

/** A provider as people know it: "xAI", not "xai". */
const named = (provider: string) => NAMES[provider] ?? provider;

/** How a connected account signs in, for the "Connected" pill's tooltip: "Google sign-in, ada@…". */
const connectedHow = (c: ProviderConnection) =>
  [methodName(c.method), c.label].filter(Boolean).join(", ");

/** Connect your own provider accounts. Keys go straight to the gateway's vault, never back. */
export function Accounts({
  client,
  onChange,
  googleSetup = false,
}: {
  client: AccountsClient;
  /** Called after an account action succeeds, so the app can reload which models are usable. */
  onChange?: () => void;
  /** Opened because Google has no sign-in app here yet: its steps show at once. */
  googleSetup?: boolean;
}) {
  /** The account whose Disconnect or Sign out was pressed: it asks first. */
  const [leaving, setLeaving] = useState<string | null>(null);
  /** Google asked for the user's own OAuth client: show the setup steps and where to paste it. */
  const [needsGoogleClient, setNeedsGoogleClient] = useState(googleSetup);
  /** The account whose key box is open: one at a time, and none until asked for. */
  const [keyFor, setKeyFor] = useState<string | null>(null);
  const accounts = useSignIn(client, {
    onChange,
    onSignedIn: (to) => to === "google" && setNeedsGoogleClient(false),
    onGoogleSetup: () => setNeedsGoogleClient(true),
  });
  const { rows, unread, notice, setNotice, noticeFor, busy, refresh, run, signIn } = accounts;

  useEffect(() => {
    void refresh();
  }, [refresh]);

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

  /** Back to Enzo's Google sign-in: the user's own client is forgotten, and a sign-in made with it. */
  const forgetGoogleSetup = () =>
    void run("google", async () => {
      await client.forgetGoogleClient();
      setNeedsGoogleClient(false);
      return { text: "Your Google setup was removed from this computer." };
    });

  const toggleKey = (provider: string) =>
    setKeyFor((open) => (open === provider ? null : provider));
  const inCard = rows?.some((r) => r.provider === noticeFor) ?? false;

  return (
    <section className="accounts" aria-label="Accounts">
      <h2>Your accounts</h2>
      <p className="muted">
        Sign in with ChatGPT, or paste an API key. Keys stay in your computer's vault.
      </p>
      {!inCard && <SignInNotice notice={notice} />}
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
                {c.connected ? (
                  <span className="pill state" title={connectedHow(c)}>
                    Connected
                  </span>
                ) : (
                  !signsIn(c) && (
                    <button
                      type="button"
                      className="pill-step needs"
                      aria-label={`${keyFor === c.provider ? "Cancel" : "Connect"} ${named(c.provider)}`}
                      aria-expanded={keyFor === c.provider}
                      disabled={busy !== null}
                      onClick={() => toggleKey(c.provider)}
                    >
                      {keyFor === c.provider ? "Cancel" : "Connect"}
                    </button>
                  )
                )}
              </div>
              <small>{c.models.length > 0 ? c.models.join(", ") : c.purpose}</small>
              {c.methods.includes("github") && c.method !== "github" && (
                <button
                  type="button"
                  className="github"
                  disabled={busy !== null}
                  onClick={signIn.github}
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
                  onClick={signIn.google}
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
                      onClick={signIn.chatgpt}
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
                  {signsIn(c) && (
                    <button
                      type="button"
                      className="link"
                      aria-expanded={keyFor === c.provider}
                      disabled={busy !== null}
                      onClick={() => toggleKey(c.provider)}
                    >
                      {keyFor === c.provider
                        ? "Cancel"
                        : `Use ${c.provider === "github" ? "a token" : "an API key"} instead`}
                    </button>
                  )}
                  {keyFor === c.provider && (
                    <>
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
                            setKeyFor(null);
                            if (!out.replaced) return { text: `Connected ${named(c.provider)}.` };
                            const ended = signedOut(c.provider, out.replaced);
                            return {
                              ...ended,
                              text: `Connected ${named(c.provider)}. ${ended.text}`,
                            };
                          })
                        }
                      />
                      <GetAKey provider={c.provider} />
                    </>
                  )}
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
                  onSubmit={async (found) => accounts.signInWithOwnGoogle(found)}
                />
              )}
              {inCard && noticeFor === c.provider && <SignInNotice notice={notice} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** It has a sign-in of its own; the others take a key, and only a key. */
const signsIn = (c: ProviderConnection) => c.methods.some((m) => m !== "api_key");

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
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => box.current?.focus(), []); // opened by a press: ready to paste
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = key.trim();
    setKey(""); // out of the page before the request even starts
    if (value) void onSubmit(value);
  };
  return (
    <form onSubmit={submit}>
      <input
        ref={box}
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
