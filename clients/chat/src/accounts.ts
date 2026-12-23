import {
  type GatewayClient,
  GatewayError,
  type GitHubSignInStart,
  type GoogleAccess,
  type ProviderConnection,
} from "@enzo/sdk";
import { reasonOf } from "./present.ts";

/** What the account screens need from the gateway. */
export type AccountsClient = Pick<
  GatewayClient,
  | "connections"
  | "connect"
  | "disconnect"
  | "checkConnection"
  | "startChatGPTSignIn"
  | "chatGPTSignIn"
  | "startGoogleSignIn"
  | "googleSignIn"
  | "setGoogleClient"
  | "forgetGoogleClient"
  | "startTavilySignIn"
  | "tavilySignIn"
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
  const finish = "Finish signing in with Google in your browser.";
  const own = `${GOOGLE_UNREVIEWED.replace(/\.$/, "")}: /login google own`;
  return `${enzos ? `${finish} ${own}` : finish}\nIf no page opened, go to:\n${url}`;
}

/** Where users see, and remove, what Enzo may do with their GitHub account. */
export const GITHUB_APPLICATIONS_URL = "https://github.com/settings/applications";

/** How to end a GitHub sign-in at GitHub, which Enzo cannot do itself (ADR 0113). */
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
}

export interface SignInOptions {
  /** Add another ChatGPT account instead of signing in to the one Enzo knows. */
  newAccount?: boolean;
  /** Open the sign-in page in the user's browser. Failing is fine: the link is shown too. */
  open(url: string): void | Promise<void>;
  /** Called once the page is open, with the link to use if no browser appeared. */
  waiting?(url: string): void;
  /** Stop waiting (e.g. the user cancelled). */
  signal?: AbortSignal;
  pollMs?: number;
  timeoutMs?: number;
  sleep?(ms: number): Promise<void>;
}

/**
 * Sign in with ChatGPT from any surface: start, open the browser, then wait for the gateway to
 * hear back from OpenAI. Never throws: the result says what happened in plain words.
 */
export async function signInWithChatGPT(
  client: Pick<AccountsClient, "startChatGPTSignIn" | "chatGPTSignIn">,
  options: SignInOptions,
): Promise<SignInResult> {
  const sleep = options.sleep ?? ((ms: number) => new Promise((r) => setTimeout(r, ms)));
  const pollMs = options.pollMs ?? 1000;
  const deadline = Date.now() + (options.timeoutMs ?? 10 * 60_000);
  try {
    const { login_id, url } = await client.startChatGPTSignIn(options.newAccount ?? false);
    try {
      await options.open(url);
    } catch {
      // No browser could be opened: the link below still works.
    }
    options.waiting?.(url);
    while (Date.now() < deadline) {
      if (options.signal?.aborted) return { ok: false, text: "ChatGPT sign-in cancelled." };
      await sleep(pollMs);
      const attempt = await client.chatGPTSignIn(login_id);
      if (attempt.status === "connected") {
        const welcome = attempt.first_time
          ? "You're using your ChatGPT plan: Enzo's GPT replies now count toward it. "
          : "";
        return {
          ok: true,
          text: `${welcome}${attempt.message ?? "Signed in with ChatGPT."}`,
          usageUrl: attempt.usage_url,
        };
      }
      if (attempt.status === "failed") {
        return { ok: false, text: attempt.message ?? "ChatGPT sign-in failed." };
      }
    }
    return { ok: false, text: "The ChatGPT sign-in timed out. Start again: /login chatgpt" };
  } catch (e: unknown) {
    if (e instanceof GatewayError && e.status === 404) {
      return { ok: false, text: "That ChatGPT sign-in expired. Start again: /login chatgpt" };
    }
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
  client: Pick<AccountsClient, "startGoogleSignIn" | "googleSignIn">,
  options: GoogleSignInOptions,
): Promise<GoogleSignInResult> {
  const sleep = options.sleep ?? ((ms: number) => new Promise((r) => setTimeout(r, ms)));
  const pollMs = options.pollMs ?? 1000;
  const deadline = Date.now() + (options.timeoutMs ?? 10 * 60_000);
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
    while (Date.now() < deadline) {
      if (options.signal?.aborted) return { ok: false, text: "Google sign-in cancelled." };
      await sleep(pollMs);
      const attempt = await client.googleSignIn(login_id);
      if (attempt.status === "connected") {
        return { ok: true, text: attempt.message ?? "Signed in with Google." };
      }
      if (attempt.status === "failed") {
        return { ok: false, text: attempt.message ?? "Google sign-in failed." };
      }
    }
    return { ok: false, text: "The Google sign-in timed out. Start again: /login google" };
  } catch (e: unknown) {
    if (e instanceof GatewayError && e.status === 404) {
      return { ok: false, text: "That Google sign-in expired. Start again: /login google" };
    }
    return { ok: false, text: reasonOf(e) };
  }
}

/**
 * Sign in with Tavily (more web searches) from any surface: start, open the browser, then wait
 * for the gateway to hear back from Tavily. Never throws: the result says what happened.
 */
export async function signInWithTavily(
  client: Pick<AccountsClient, "startTavilySignIn" | "tavilySignIn">,
  options: Omit<SignInOptions, "newAccount">,
): Promise<SignInResult> {
  const sleep = options.sleep ?? ((ms: number) => new Promise((r) => setTimeout(r, ms)));
  const pollMs = options.pollMs ?? 1000;
  const deadline = Date.now() + (options.timeoutMs ?? 10 * 60_000);
  try {
    const { login_id, url } = await client.startTavilySignIn();
    try {
      await options.open(url);
    } catch {
      // No browser could be opened: the link below still works.
    }
    options.waiting?.(url);
    while (Date.now() < deadline) {
      if (options.signal?.aborted) return { ok: false, text: "Tavily sign-in cancelled." };
      await sleep(pollMs);
      const attempt = await client.tavilySignIn(login_id);
      if (attempt.status === "connected") {
        return { ok: true, text: attempt.message ?? "Signed in with Tavily." };
      }
      if (attempt.status === "failed") {
        return { ok: false, text: attempt.message ?? "Tavily sign-in failed." };
      }
    }
    return { ok: false, text: "The Tavily sign-in timed out. Start again: /login tavily" };
  } catch (e: unknown) {
    if (e instanceof GatewayError && e.status === 404) {
      return { ok: false, text: "That Tavily sign-in expired. Start again: /login tavily" };
    }
    return { ok: false, text: reasonOf(e) };
  }
}

export interface GitHubSignInOptions {
  /** Display the code and verification link before any browser opens. */
  waiting?(started: GitHubSignInStart): void | Promise<void>;
  /** Open the verification page in the user's browser (optional: web lets the user choose). */
  open?(url: string): void | Promise<void>;
  signal?: AbortSignal;
  pollMs?: number;
  timeoutMs?: number;
  sleep?(ms: number): Promise<void>;
}

/**
 * Sign in with GitHub (device flow) from any surface: show the code and verification link first,
 * optionally open the browser, then poll until connected. Never throws.
 */
export async function signInWithGitHub(
  client: Pick<AccountsClient, "startGitHubSignIn" | "gitHubSignIn">,
  options: GitHubSignInOptions,
): Promise<SignInResult> {
  const sleep =
    options.sleep ??
    ((ms: number) =>
      new Promise<void>((resolve) => {
        if (options.signal?.aborted) return resolve();
        const timer = setTimeout(() => {
          options.signal?.removeEventListener("abort", onAbort);
          resolve();
        }, ms);
        const onAbort = () => {
          clearTimeout(timer);
          resolve();
        };
        options.signal?.addEventListener("abort", onAbort, { once: true });
      }));
  try {
    const started = await client.startGitHubSignIn();
    await options.waiting?.(started);
    if (options.open) {
      try {
        await options.open(started.verification_url);
      } catch {
        // No browser could be opened: the visible link still works.
      }
    }
    const pollMs = options.pollMs ?? (started.interval > 0 ? started.interval * 1000 : 1000);
    const timeoutMs =
      options.timeoutMs ?? (started.expires_in > 0 ? started.expires_in * 1000 : 10 * 60_000);
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (options.signal?.aborted) return { ok: false, text: "GitHub sign-in cancelled." };
      await sleep(pollMs);
      if (options.signal?.aborted) return { ok: false, text: "GitHub sign-in cancelled." };
      const attempt = await client.gitHubSignIn(started.login_id);
      if (attempt.status === "connected") {
        const text = attempt.message ?? "Signed in with GitHub.";
        if (!attempt.install_url) return { ok: true, text };
        try {
          await options.open?.(attempt.install_url);
        } catch {
          // No browser could be opened: the visible link still works.
        }
        return { ok: true, text, repositoriesUrl: attempt.install_url };
      }
      if (attempt.status === "failed") {
        return { ok: false, text: attempt.message ?? "GitHub sign-in failed." };
      }
    }
    return { ok: false, text: "The GitHub sign-in timed out. Start again: /login github" };
  } catch (e: unknown) {
    if (e instanceof GatewayError && e.status === 404) {
      return { ok: false, text: "That GitHub sign-in expired. Start again: /login github" };
    }
    return { ok: false, text: reasonOf(e) };
  }
}
