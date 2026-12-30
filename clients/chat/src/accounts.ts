import type { GatewayClient, GitHubSignInStart, GoogleAccess, ProviderConnection } from "@enzo/sdk";
import { reasonOf } from "./present.ts";
import { type WaitOptions, waitForSignIn } from "./signIn.ts";

/** What the account screens need from the gateway. */
export type AccountsClient = Pick<
  GatewayClient,
  | "connections"
  | "connect"
  | "disconnect"
  | "checkConnection"
  | "startChatGPTSignIn"
  | "chatGPTSignIn"
  | "cancelChatGPTSignIn"
  | "startGoogleSignIn"
  | "googleSignIn"
  | "cancelGoogleSignIn"
  | "setGoogleClient"
  | "forgetGoogleClient"
  | "startTavilySignIn"
  | "tavilySignIn"
  | "cancelTavilySignIn"
  | "startGitHubSignIn"
  | "gitHubSignIn"
  | "cancelGitHubSignIn"
>;

/** What the guided first run needs beyond the accounts (ADR 0048). */
export type SetupClient = Pick<GatewayClient, "setup" | "finishSetup" | "desktopPermissions">;

/** Where users review and limit what Enzo uses of their ChatGPT plan (OpenAI's guidance). */
export const CHATGPT_USAGE_URL = "https://chatgpt.com/settings/usage";

/** Where users see, and remove, what Enzo may do with their Google account. */
export const GOOGLE_PERMISSIONS_URL = "https://myaccount.google.com/connections";

/**
 * Said while signing in with the Google app Enzo ships (ADR 0112): Google has not reviewed it yet,
 * so it warns first, and it stops new sign-ins once the app has had its 100 users.
 */
export const GOOGLE_UNREVIEWED =
  "Google hasn't reviewed Enzo yet, so it may show a warning: choose Advanced, then Go to Enzo. If Google blocks the sign-in, use your own Google setup.";

/** The steps for a user's own Google client. */
export const GOOGLE_SETUP_DOC =
  "https://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/google.md";

/** Where to make a key for an account, and why it takes one: only where it offers no sign-in. */
export interface KeyHelp {
  page: string;
  why?: string;
}

const KEY_HELP: Record<string, KeyHelp> = {
  openai: { page: "https://platform.openai.com/api-keys" },
  anthropic: {
    page: "https://platform.claude.com/settings/keys",
    why: "Claude has no sign-in for other apps, so it takes a key.",
  },
  xai: {
    page: "https://console.x.ai",
    why: "xAI opens its sign-in only to chosen partners, so it takes a key.",
  },
  moonshot: {
    page: "https://platform.kimi.ai/console/api-keys",
    why: "Kimi has no public sign-in for other apps, so it takes a key.",
  },
  gemini: {
    page: "https://aistudio.google.com/apikey",
    why: "Google lets only a few apps sign in to Gemini, so it takes a key. Use one with billing on: with a free key, Google may read what Enzo sends and learn from it.",
  },
  maps: {
    page: "https://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/maps.md#setup",
    why: "Google bills Maps to your own project, so it takes a key.",
  },
};

/** How to get a key for this account, if Enzo knows. */
export function keyHelp(provider: string): KeyHelp | null {
  return KEY_HELP[provider] ?? null;
}

/** Whether signing in to Google uses the app Enzo ships. Not known (an error): no. */
export async function usesEnzosGoogle(
  client: Pick<AccountsClient, "connections">,
): Promise<boolean> {
  try {
    const rows = await client.connections();
    return rows.find((c) => c.provider === "google")?.sign_in_app === "enzo";
  } catch {
    return false;
  }
}

/** The words while a terminal waits for Google: the link has a line of its own, never wrapped. */
export function googleWaiting(url: string, enzos: boolean): string {
  const finish = "Finish signing in with Google in your browser (Esc cancels).";
  const own = `${GOOGLE_UNREVIEWED.replace(/\.$/, "")}: /login google own`;
  return `${enzos ? `${finish} ${own}` : finish}\nIf no page opened, go to:\n${url}`;
}

/** Where users see, and remove, what Enzo may do with their GitHub account. */
export const GITHUB_APPLICATIONS_URL = "https://github.com/settings/applications";

/** How to end a GitHub sign-in at GitHub, when GitHub did not confirm that Enzo ended it (ADR 0127). */
export const GITHUB_MANUAL =
  "To be sure, open the Authorized GitHub Apps tab in your GitHub Settings → Applications and press Revoke next to Enzo Personal Agent. To take away its repositories too, uninstall it under Installed GitHub Apps.";

/** Where users see their Tavily keys; a sign-in uses the one Tavily names `mcp_auth_default`. */
export const TAVILY_ACCOUNT_URL = "https://app.tavily.com";

/** How to end a Tavily sign-in at Tavily, which Enzo cannot do itself (ADR 0114). */
export const TAVILY_MANUAL =
  "To be sure, delete the key named mcp_auth_default in your Tavily account. Other apps signed in to Tavily use it too.";

/** One plain line per provider: state, how to fix it, and which models it unlocks. */
export function describeConnection(c: ProviderConnection): string {
  const how = [
    methodName(c.method),
    c.label,
    c.connected_at ? `since ${c.connected_at.slice(0, 10)}` : null,
  ]
    .filter(Boolean)
    .join(", ");
  const login = c.methods.includes("chatgpt")
    ? "/login chatgpt (your ChatGPT plan) or /login openai (API key)"
    : c.methods.includes("google")
      ? "/login google (or /login google read: reading only)"
      : c.methods.includes("github")
        ? "/login github (or /login github token)"
        : c.methods.includes("tavily")
          ? "/login tavily (or /login tavily key)"
          : `/login ${c.provider}`;
  const state = c.connected ? `connected (${how})` : `not connected: ${login}`;
  const unlocks = c.models.length > 0 ? c.models.join(", ") : (c.purpose ?? c.tools.join(", "));
  const line = `${c.provider}: ${state} · ${unlocks}`;
  return c.problem ? `${line}\n  ${c.problem}` : line;
}

/** How an account was connected, in words. */
export function methodName(method: string | null): string {
  if (method === "api_key") return "API key";
  if (method === "chatgpt") return "ChatGPT plan";
  if (method === "google") return "Google sign-in";
  if (method === "github") return "GitHub sign-in";
  if (method === "tavily") return "Tavily sign-in";
  if (method === "environment") return "environment variable";
  return method ?? "unknown";
}

export interface SignInResult {
  ok: boolean;
  text: string;
  /** On success: where the user reviews and limits Enzo's use of their plan. */
  usageUrl?: string;
  /** GitHub, on success, when no repository is chosen yet: the page where the user picks them. */
  repositoriesUrl?: string;
  /** The user changed their mind: nothing went wrong. */
  cancelled?: true;
}

/** A client that may also cancel: every current gateway can. */
type Can<T extends keyof AccountsClient, C extends keyof AccountsClient> = Pick<AccountsClient, T> &
  Partial<Pick<AccountsClient, C>>;

export interface SignInOptions extends WaitOptions {
  /** Add another ChatGPT account instead of signing in to the one Enzo knows. */
  newAccount?: boolean;
  /** Open the sign-in page in the user's browser. Failing is fine: the link is shown too. */
  open(url: string): void | Promise<void>;
  /** Called once the page is open, with the link to use if no browser appeared. */
  waiting?(url: string): void;
}

/**
 * Sign in with ChatGPT from any surface: start, open the browser, then wait for the gateway to
 * hear back from OpenAI. Never throws: the result says what happened in plain words.
 */
export async function signInWithChatGPT(
  client: Can<"startChatGPTSignIn" | "chatGPTSignIn", "cancelChatGPTSignIn">,
  options: SignInOptions,
): Promise<SignInResult> {
  try {
    const { login_id, url } = await client.startChatGPTSignIn(options.newAccount ?? false);
    try {
      await options.open(url);
    } catch {
      // No browser could be opened: the link below still works.
    }
    options.waiting?.(url);
    const waited = await waitForSignIn(
      {
        who: "ChatGPT",
        again: "Start again: /login chatgpt",
        look: () => client.chatGPTSignIn(login_id),
        cancel: async () => client.cancelChatGPTSignIn?.(login_id),
      },
      options,
    );
    if (!waited.ok) return waited;
    const { first_time, message, usage_url } = waited.attempt;
    const welcome = first_time
      ? "You're using your ChatGPT plan: Enzo's GPT replies now count toward it. "
      : "";
    return {
      ok: true,
      text: `${welcome}${message ?? "Signed in with ChatGPT."}`,
      usageUrl: usage_url,
    };
  } catch (e: unknown) {
    return { ok: false, text: reasonOf(e) };
  }
}

export interface GoogleSignInOptions extends Omit<SignInOptions, "newAccount"> {
  /** "full" (read, send, edit; the default) or "read" (reading only). */
  access?: GoogleAccess;
}

export interface GoogleSignInResult extends SignInResult {
  /** No OAuth client is set up yet: ask for the user's own client file, then try again. */
  needsClient?: boolean;
}

/**
 * Sign in with Google (Gmail and Calendar) from any surface: start, open the browser, then wait
 * for the gateway to hear back from Google. Never throws: the result says what happened.
 */
export async function signInWithGoogle(
  client: Can<"startGoogleSignIn" | "googleSignIn", "cancelGoogleSignIn">,
  options: GoogleSignInOptions,
): Promise<GoogleSignInResult> {
  try {
    const started = await client.startGoogleSignIn(options.access ?? "full");
    if (started.needs_client || !started.login_id || !started.url) {
      return {
        ok: false,
        needsClient: true,
        text: started.message ?? "Google needs your own OAuth client first.",
      };
    }
    const { login_id, url } = started;
    try {
      await options.open(url);
    } catch {
      // No browser could be opened: the link below still works.
    }
    options.waiting?.(url);
    const waited = await waitForSignIn(
      {
        who: "Google",
        again: "Start again: /login google",
        look: () => client.googleSignIn(login_id),
        cancel: async () => client.cancelGoogleSignIn?.(login_id),
      },
      options,
    );
    if (!waited.ok) return waited;
    return { ok: true, text: waited.attempt.message ?? "Signed in with Google." };
  } catch (e: unknown) {
    return { ok: false, text: reasonOf(e) };
  }
}

/**
 * Sign in with Tavily (more web searches) from any surface: start, open the browser, then wait
 * for the gateway to hear back from Tavily. Never throws: the result says what happened.
 */
export async function signInWithTavily(
  client: Can<"startTavilySignIn" | "tavilySignIn", "cancelTavilySignIn">,
  options: Omit<SignInOptions, "newAccount">,
): Promise<SignInResult> {
  try {
    const { login_id, url } = await client.startTavilySignIn();
    try {
      await options.open(url);
    } catch {
      // No browser could be opened: the link below still works.
    }
    options.waiting?.(url);
    const waited = await waitForSignIn(
      {
        who: "Tavily",
        again: "Start again: /login tavily",
        look: () => client.tavilySignIn(login_id),
        cancel: async () => client.cancelTavilySignIn?.(login_id),
      },
      options,
    );
    if (!waited.ok) return waited;
    return { ok: true, text: waited.attempt.message ?? "Signed in with Tavily." };
  } catch (e: unknown) {
    return { ok: false, text: reasonOf(e) };
  }
}

export interface GitHubSignInOptions extends WaitOptions {
  /** Ask for a code to type: the user's browser is not on the computer running Enzo, or they chose it. */
  code?: boolean;
  /** Before any browser opens: `started.url` is GitHub's page (one click); without it, show the code. */
  waiting?(started: GitHubSignInStart): void | Promise<void>;
  /** Open a page in the user's browser (optional: with a code, the web app lets the user choose). */
  open?(url: string): void | Promise<void>;
  /** Signed in: the browser is on GitHub's page for choosing repositories now, at `url`. */
  choosing?(message: string, url: string): void;
}

/**
 * Sign in with GitHub from any surface. One click where GitHub can come back to Enzo (ADR 0127):
 * open its page, then wait for the user to approve and choose repositories. Elsewhere: show the
 * code first, then the page to type it on. Never throws.
 */
export async function signInWithGitHub(
  client: Can<"startGitHubSignIn" | "gitHubSignIn", "cancelGitHubSignIn">,
  options: GitHubSignInOptions,
): Promise<SignInResult> {
  try {
    const started = await client.startGitHubSignIn(!options.code);
    await options.waiting?.(started);
    if (options.open) {
      try {
        await options.open(started.url ?? started.verification_url);
      } catch {
        // No browser could be opened: the visible link still works.
      }
    }
    const { login_id, interval, expires_in } = started;
    let told = false;
    const waited = await waitForSignIn(
      {
        who: "GitHub",
        again: "Start again: /login github",
        look: async () => {
          const attempt = await client.gitHubSignIn(login_id);
          if (attempt.status === "pending" && attempt.install_url && !told) {
            told = true;
            options.choosing?.(attempt.message ?? "Signed in with GitHub.", attempt.install_url);
          }
          return attempt;
        },
        cancel: async () => client.cancelGitHubSignIn?.(login_id),
        waitFirst: true,
      },
      {
        ...(interval > 0 ? { pollMs: interval * 1000 } : {}),
        ...(expires_in > 0 ? { timeoutMs: expires_in * 1000 } : {}),
        ...options,
      },
    );
    if (!waited.ok) return waited;
    const text = waited.attempt.message ?? "Signed in with GitHub.";
    const repositories = waited.attempt.install_url;
    if (!repositories) return { ok: true, text };
    try {
      // In one click the browser was there already.
      if (!started.url) await options.open?.(repositories);
    } catch {
      // No browser could be opened: the visible link still works.
    }
    return { ok: true, text, repositoriesUrl: repositories };
  } catch (e: unknown) {
    return { ok: false, text: reasonOf(e) };
  }
}
