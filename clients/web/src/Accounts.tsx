import {
  type AccountsClient,
  CHATGPT_USAGE_URL,
  describeTelegram,
  GOOGLE_PERMISSIONS_URL,
  localZone,
  methodName,
  PAIR_CODE,
  signInWithChatGPT,
  signInWithGoogle,
  type TelegramClient,
} from "@enzo/chat";
import type { Disconnected, ProviderConnection, TelegramStatus } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useState } from "react";

interface Notice {
  text: string;
  error?: boolean;
  /** A link the notice points to, e.g. the sign-in page when no tab opened. */
  link?: { href: string; label: string };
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
  telegram: "Telegram",
};

/** A provider as people know it: "xAI", not "xai". */
const named = (provider: string) => NAMES[provider] ?? provider;

/** The gateway's message puts a link on its last line: show it as a link. */
function withLink(text: string, label: string): Notice {
  const [words, ...rest] = text.split("\n");
  const href = rest.at(-1);
  return href?.startsWith("https://")
    ? { text: words ?? text, link: { href, label } }
    : { text, error: true };
}

/** A tab opened inside the click (so it is not blocked), cut off from this page. */
function blankTab(): Window | null {
  const tab = window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  return tab;
}

const failure = (e: unknown): Notice => ({
  text: e instanceof Error ? e.message : String(e),
  error: true,
});

/** Connect your own provider accounts. Keys go straight to the gateway's vault, never back. */
export function Accounts({
  client,
  telegram,
  onChange,
}: {
  client: AccountsClient;
  /** Pairing and deliveries for the user's Telegram bot (ADR 0046). */
  telegram?: TelegramClient;
  /** Called after an account action succeeds, so the app can reload which models are usable. */
  onChange?: () => void;
}) {
  const [rows, setRows] = useState<ProviderConnection[] | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  /** Google asked for the user's own OAuth client file: show where to paste it. */
  const [needsGoogleClient, setNeedsGoogleClient] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setRows(await client.connections());
    } catch (e: unknown) {
      setNotice(failure(e));
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const continueWithChatGPT = (newAccount = false) => {
    const tab = blankTab();
    void run("openai", async () => {
      const result = await signInWithChatGPT(client, {
        newAccount,
        open: (url) => {
          if (tab) tab.location.href = url;
          else throw new Error("no tab");
        },
        waiting: (url) =>
          setNotice({
            text: "Finish signing in with ChatGPT in the new tab.",
            link: { href: url, label: "Open the sign-in page" },
          }),
      });
      return result.ok
        ? {
            text: result.text,
            link: { href: result.usageUrl ?? CHATGPT_USAGE_URL, label: "Manage usage" },
          }
        : { text: result.text, error: true };
    });
  };

  /** Opens its tab inside the click (or submit), so the browser does not block it. */
  const continueWithGoogle = (clientFile?: string) => {
    const tab = blankTab();
    void run("google", async () => {
      if (clientFile) await client.setGoogleClient(clientFile);
      const result = await signInWithGoogle(client, {
        open: (url) => {
          if (tab) tab.location.href = url;
          else throw new Error("no tab");
        },
        waiting: (url) =>
          setNotice({
            text: "Finish signing in with Google in the new tab.",
            link: { href: url, label: "Open the sign-in page" },
          }),
      });
      if (result.needsClient) {
        tab?.close();
        setNeedsGoogleClient(true);
        return withLink(result.text, "Setup steps");
      }
      setNeedsGoogleClient(false);
      return result.ok ? { text: result.text } : { text: result.text, error: true };
    });
  };

  const run = async (provider: string, action: () => Promise<Notice>) => {
    setBusy(provider);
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

  return (
    <section className="accounts" aria-label="Accounts">
      <h2>Your accounts</h2>
      <p className="muted">
        Enzo runs on your own model accounts: sign in with ChatGPT, or paste an API key. Keys are
        checked, then kept in your computer's vault.
      </p>
      {notice && (
        <p role={notice.error ? "alert" : "status"}>
          {notice.text}
          {notice.link && (
            <>
              {" "}
              <a href={notice.link.href} target="_blank" rel="noopener noreferrer">
                {notice.link.label}
              </a>
            </>
          )}
        </p>
      )}
      {rows === null ? (
        <p role="status">Loading accounts…</p>
      ) : (
        <ul>
          {rows.map((c) => (
            <li key={c.provider} className={c.connected ? "account on" : "account"}>
              <div className="account-head">
                <strong>{named(c.provider)}</strong>
                <span className="pill">{c.connected ? "Connected" : "Not connected"}</span>
              </div>
              <small>{c.models.length > 0 ? c.models.join(", ") : c.purpose}</small>
              {c.connected ? (
                <span className="account-state">
                  {" "}
                  Connected ({methodName(c.method, c.provider)}
                  {c.label ? `, ${c.label}` : ""}
                  {c.connected_at ? `, since ${c.connected_at.slice(0, 10)}` : ""}){" "}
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
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() =>
                      void run(c.provider, async () => {
                        return signedOut(c.provider, await client.disconnect(c.provider));
                      })
                    }
                  >
                    {c.method === "chatgpt" || c.method === "google" ? "Sign out" : "Disconnect"}
                  </button>
                  {c.provider === "telegram" && telegram && <TelegramPairing client={telegram} />}
                </span>
              ) : c.methods.includes("google") ? (
                <>
                  <button
                    type="button"
                    className="google"
                    disabled={busy !== null}
                    onClick={() => continueWithGoogle()}
                  >
                    Continue with Google
                  </button>
                  {needsGoogleClient && (
                    <KeyForm
                      provider={c.provider}
                      label="Google OAuth client file"
                      placeholder="Paste the client file (JSON)"
                      disabled={busy !== null}
                      onSubmit={async (file) => continueWithGoogle(file)}
                    />
                  )}
                </>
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
                  <KeyForm
                    provider={c.provider}
                    {...(c.provider === "telegram"
                      ? {
                          label: "Telegram bot token",
                          placeholder: "Paste the token from @BotFather",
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
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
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

/** The bot is connected: pair the user's Telegram account, and choose where reports go. */
function TelegramPairing({ client }: { client: TelegramClient }) {
  const [status, setStatus] = useState<TelegramStatus | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const act = async (work: () => Promise<TelegramStatus>) => {
    setError(null);
    try {
      setStatus(await work());
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  useEffect(() => {
    client.telegram().then(setStatus, (e: unknown) => {
      setError(e instanceof Error ? e.message : String(e));
    });
  }, [client]);
  if (status === null) return null;
  return (
    <div className="telegram">
      <p className="muted" style={{ whiteSpace: "pre-line" }}>
        {describeTelegram(status)}
      </p>
      {error && <p role="alert">{error}</p>}
      {!status.paired && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const typed = code.trim();
            setCode("");
            if (PAIR_CODE.test(typed)) void act(() => client.pairTelegram(typed, localZone()));
            else setError("The code is the six digits your bot sent you.");
          }}
        >
          <input
            aria-label="Telegram pairing code"
            placeholder="Code from your bot"
            inputMode="numeric"
            autoComplete="off"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <button type="submit" disabled={!code.trim()}>
            Pair
          </button>
        </form>
      )}
      {status.paired && (
        <label>
          <input
            type="checkbox"
            checked={status.deliver}
            onChange={(e) => {
              const on = e.target.checked;
              void act(() => client.telegramDeliver(on));
            }}
          />{" "}
          Send reminders and reports to Telegram too
        </label>
      )}
    </div>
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
