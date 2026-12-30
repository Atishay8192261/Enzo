import type { ProviderConnection } from "@enzo/sdk";
import { vi } from "vitest";
import type { SignInClient } from "./SignIn.tsx";

/** An account as the gateway lists it: Google and GitHub sign in with Enzo's own apps. */
export function accountRow(
  provider: string,
  more: Partial<ProviderConnection> = {},
): ProviderConnection {
  return {
    provider,
    connected: false,
    method: null,
    connected_at: null,
    methods: [],
    models: [],
    tools: [],
    purpose: null,
    label: null,
    ...(provider === "google" ? { methods: ["google"], sign_in_app: "enzo" as const } : {}),
    ...(provider === "github" ? { methods: ["github", "api_key"], one_click: true } : {}),
    ...more,
  };
}

/** The gateway's side of signing in. A sign-in waits until `finish()`; the account is then listed. */
export function signInFake(
  start: ProviderConnection[] = [accountRow("google"), accountRow("github")],
) {
  let rows = start;
  let done = false;
  const connect = (provider: string) => {
    rows = rows.map((r) => (r.provider === provider ? { ...r, connected: true } : r));
  };
  const attempt = (provider: string, message: string) => async () => {
    if (!done) return { status: "pending" as const, message: null };
    connect(provider);
    return { status: "connected" as const, message };
  };
  const url = (service: string) => `http://127.0.0.1:8787/auth/${service}/1`;
  return {
    finish: () => {
      done = true;
    },
    connections: vi.fn(async () => rows),
    setGoogleClient: vi.fn(async () => {}),
    startChatGPTSignIn: vi.fn(async () => ({ login_id: "c1", url: url("chatgpt") })),
    chatGPTSignIn: vi.fn(async () => ({
      ...(await attempt("openai", "Signed in with ChatGPT as ada@example.com.")()),
      first_time: false,
      usage_url: "https://chatgpt.com/settings/usage",
    })),
    startGoogleSignIn: vi.fn(async () => ({
      login_id: "g1",
      url: url("google"),
      needs_client: false,
      message: null,
    })),
    googleSignIn: vi.fn(attempt("google", "Signed in to Google as ada@example.com.")),
    startGitHubSignIn: vi.fn(async (browser?: boolean) => ({
      login_id: "h1",
      ...(browser ? { url: url("github") } : {}),
      verification_url: browser ? "" : "https://github.com/login/device",
      user_code: browser ? "" : "ABCD-1234",
      interval: 0.001,
      expires_in: 900,
    })),
    gitHubSignIn: vi.fn(attempt("github", "Signed in to GitHub as ada.")),
  } satisfies SignInClient & { finish: () => void };
}

/** The tab a sign-in button opens: where it was sent, and whether Enzo closed it. */
export function fakeTab() {
  const tab = { location: { href: "about:blank" }, opener: {}, close: vi.fn() };
  const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  return { tab, open };
}
