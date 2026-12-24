import { GatewayError, GatewayUnreachableError } from "@enzo/sdk";
import { describe, expect, it, vi } from "vitest";
import {
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  signInWithTavily,
} from "./accounts.ts";
import { signInToConnector } from "./chat.ts";

const pending = { status: "pending" as const, message: null };
const connected = { status: "connected" as const, message: "Signed in." };
const ended = { status: "failed" as const, message: "It was cancelled." };
const started = { login_id: "l1", url: "http://127.0.0.1:8787/auth/x/l1" };
const github = {
  login_id: "l1",
  verification_url: "https://github.com/login/device",
  user_code: "ABCD-1234",
  interval: 30,
  expires_in: 900,
};

type Look = () => Promise<never>;
interface Way {
  name: string;
  /** Signs in with this look and cancel; the page is opened by `opened`. */
  run(look: Look, cancel: Look, options: object, opened: () => void): Promise<object>;
}
const WAYS: Way[] = [
  {
    name: "ChatGPT",
    run: (look, cancel, options, open) =>
      signInWithChatGPT(
        {
          startChatGPTSignIn: async () => started,
          chatGPTSignIn: look,
          cancelChatGPTSignIn: cancel,
        },
        { ...options, open },
      ),
  },
  {
    name: "Google",
    run: (look, cancel, options, open) =>
      signInWithGoogle(
        {
          startGoogleSignIn: async () => ({ ...started, needs_client: false, message: null }),
          googleSignIn: look,
          cancelGoogleSignIn: cancel,
        },
        { ...options, open },
      ),
  },
  {
    name: "Tavily",
    run: (look, cancel, options, open) =>
      signInWithTavily(
        {
          startTavilySignIn: async () => started,
          tavilySignIn: look,
          cancelTavilySignIn: cancel,
        },
        { ...options, open },
      ),
  },
  {
    name: "GitHub",
    run: (look, cancel, options, open) =>
      signInWithGitHub(
        {
          startGitHubSignIn: async () => github,
          gitHubSignIn: look,
          cancelGitHubSignIn: cancel,
        },
        { ...options, open },
      ),
  },
  {
    name: "a connector",
    run: (look, cancel, options, open) =>
      signInToConnector(
        { connectorSignIn: look, cancelConnectorSignIn: cancel },
        async () => started,
        { ...options, open },
      ),
  },
];

describe.each(WAYS)("signing in: $name", ({ run }) => {
  it("ends at once in Enzo too when the user cancels", async () => {
    const stop = new AbortController();
    const cancel = vi.fn(async () => ended as never);
    const result = await run(
      async () => pending as never,
      cancel,
      { signal: stop.signal, pollMs: 60_000 }, // it never waits for the next look
      () => void setTimeout(() => stop.abort(), 5),
    );
    expect(result).toMatchObject({ ok: false, cancelled: true });
    expect(result).toHaveProperty("text", expect.stringContaining("sign-in"));
    expect(result).toHaveProperty("text", expect.stringContaining("cancelled."));
    expect(cancel).toHaveBeenCalledExactlyOnceWith("l1");
  });

  it("says it is connected when that happened just before the cancel", async () => {
    const stop = new AbortController();
    const result = await run(
      async () => pending as never,
      async () => connected as never,
      { signal: stop.signal, pollMs: 60_000 },
      () => void setTimeout(() => stop.abort(), 5),
    );
    expect(result).toMatchObject({ ok: true });
  });

  it("waits while Enzo restarts, then says to start again", async () => {
    const looks = [
      () => pending,
      () => {
        throw new GatewayUnreachableError("http://127.0.0.1:8787");
      },
      () => {
        throw new GatewayError("/x failed: HTTP 404: this sign-in expired: start again", 404);
      },
    ];
    const result = await run(
      async () => looks.shift()?.() as never,
      vi.fn(),
      { pollMs: 1, sleep: async () => {} },
      () => {},
    );
    expect(result).toEqual({ ok: false, text: expect.stringMatching(/expired\. Start again/) });
  });

  it("never shows an address and a code instead of a reason", async () => {
    const result = await run(
      async () => {
        throw new GatewayError("/connections/x failed: HTTP 500", 500);
      },
      vi.fn(),
      { pollMs: 1, sleep: async () => {} },
      () => {},
    );
    expect(result).toEqual({ ok: false, text: "Enzo hit an error. Try again." });
  });
});
