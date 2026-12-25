import { type ChatGPTSignInStatus, GatewayError, type ProviderConnection } from "@enzo/sdk";
import { describe, expect, it, vi } from "vitest";
import {
  describeConnection,
  signInWithChatGPT,
  signInWithGitHub,
  signInWithGoogle,
  signInWithTavily,
} from "./accounts.ts";
import { signInToConnector } from "./chat.ts";

const base: ProviderConnection = {
  provider: "anthropic",
  connected: false,
  method: null,
  connected_at: null,
  methods: ["api_key"],
  models: ["claude-opus-5-5", "claude-sonnet-5-5"],
  tools: [],
  purpose: null,
  label: null,
};

describe("accounts", () => {
  it("describes connected and unconnected providers", () => {
    expect(describeConnection(base)).toBe(
      "anthropic: not connected: /login anthropic · claude-opus-5-5, claude-sonnet-5-5",
    );
    const on = {
      ...base,
      connected: true,
      method: "api_key",
      connected_at: "2026-11-17T21:00:00Z",
    };
    expect(describeConnection(on)).toBe(
      "anthropic: connected (API key, since 2026-11-17) · claude-opus-5-5, claude-sonnet-5-5",
    );
    const env = { ...base, connected: true, method: "environment" };
    expect(describeConnection(env)).toBe(
      "anthropic: connected (environment variable) · claude-opus-5-5, claude-sonnet-5-5",
    );
    const search = {
      ...base,
      provider: "tavily",
      models: [],
      tools: ["web_search"],
      purpose: "optional: raises web search limits (search works without it)",
    };
    expect(describeConnection(search)).toBe(
      "tavily: not connected: /login tavily · optional: raises web search limits (search works without it)",
    );
    expect(describeConnection({ ...search, methods: ["tavily", "api_key"] })).toContain(
      "not connected: /login tavily (or /login tavily key)",
    );
  });
});

describe("ChatGPT accounts", () => {
  it("names the plan sign-in and how to connect", () => {
    const openai = {
      ...base,
      provider: "openai",
      methods: ["chatgpt", "api_key"],
      models: ["gpt"],
    };
    expect(describeConnection(openai)).toBe(
      "openai: not connected: /login chatgpt (your ChatGPT plan) or /login openai (API key) · gpt",
    );
    const signedIn = { ...openai, connected: true, method: "chatgpt", label: "ada@example.com" };
    expect(describeConnection(signedIn)).toBe(
      "openai: connected (ChatGPT plan, ada@example.com) · gpt",
    );
  });
});

const STARTED = { login_id: "l1", url: "http://127.0.0.1:8787/auth/chatgpt/l1" };

function attempt(status: ChatGPTSignInStatus["status"], over: Partial<ChatGPTSignInStatus> = {}) {
  return {
    status,
    message: status === "connected" ? "Signed in with ChatGPT as ada@example.com." : null,
    first_time: false,
    usage_url: "https://chatgpt.com/settings/usage",
    ...over,
  };
}

const instant = { sleep: async () => {}, pollMs: 1 };

describe("signInWithChatGPT", () => {
  it("opens the page, waits for the browser, then reports the account", async () => {
    const replies = [
      attempt("pending"),
      attempt("pending"),
      attempt("connected", { first_time: true }),
    ];
    const client = {
      startChatGPTSignIn: vi.fn(async () => STARTED),
      chatGPTSignIn: vi.fn(async () => replies.shift() ?? attempt("connected")),
    };
    const open = vi.fn();
    const waiting = vi.fn();
    const result = await signInWithChatGPT(client, { open, waiting, ...instant });
    expect(open).toHaveBeenCalledWith(STARTED.url);
    expect(waiting).toHaveBeenCalledWith(STARTED.url);
    expect(client.chatGPTSignIn).toHaveBeenCalledTimes(3);
    expect(result).toEqual({
      ok: true,
      text: "You're using your ChatGPT plan: Enzo's GPT replies now count toward it. Signed in with ChatGPT as ada@example.com.",
      usageUrl: "https://chatgpt.com/settings/usage",
    });
  });

  it("keeps waiting when no browser opened: the link is shown instead", async () => {
    const client = {
      startChatGPTSignIn: async () => STARTED,
      chatGPTSignIn: async () => attempt("connected"),
    };
    const waiting = vi.fn();
    const open = () => {
      throw new Error("no browser");
    };
    const result = await signInWithChatGPT(client, { open, waiting, ...instant });
    expect(waiting).toHaveBeenCalledWith(STARTED.url);
    expect(result.ok).toBe(true);
  });

  it("reports a failed, expired, timed out or cancelled sign-in in plain words", async () => {
    const failed = await signInWithChatGPT(
      {
        startChatGPTSignIn: async () => STARTED,
        chatGPTSignIn: async () => attempt("failed", { message: "The sign-in was cancelled." }),
      },
      { open: () => {}, ...instant },
    );
    expect(failed).toEqual({ ok: false, text: "The sign-in was cancelled." });

    const expired = await signInWithChatGPT(
      {
        startChatGPTSignIn: async () => STARTED,
        chatGPTSignIn: async () => {
          throw new GatewayError("gone", 404);
        },
      },
      { open: () => {}, ...instant },
    );
    expect(expired.text).toBe("That ChatGPT sign-in expired. Start again: /login chatgpt");

    const slow = await signInWithChatGPT(
      { startChatGPTSignIn: async () => STARTED, chatGPTSignIn: async () => attempt("pending") },
      { open: () => {}, timeoutMs: 0, ...instant },
    );
    expect(slow.text).toBe("The ChatGPT sign-in timed out. Start again: /login chatgpt");

    const stop = new AbortController();
    stop.abort();
    const cancelled = await signInWithChatGPT(
      { startChatGPTSignIn: async () => STARTED, chatGPTSignIn: async () => attempt("pending") },
      { open: () => {}, signal: stop.signal, ...instant },
    );
    expect(cancelled.text).toBe("ChatGPT sign-in cancelled.");
  });

  it("passes newAccount through", async () => {
    const startChatGPTSignIn = vi.fn(async () => STARTED);
    await signInWithChatGPT(
      { startChatGPTSignIn, chatGPTSignIn: async () => attempt("connected") },
      { open: () => {}, newAccount: true, ...instant },
    );
    expect(startChatGPTSignIn).toHaveBeenCalledWith(true);
  });
});

const GOOGLE_STARTED = {
  login_id: "g1",
  url: "http://127.0.0.1:8787/auth/google/g1",
  needs_client: false,
  message: null,
};

describe("Google accounts", () => {
  it("names the sign-in and both ways to connect", () => {
    const google = {
      ...base,
      provider: "google",
      methods: ["google"],
      models: [],
      tools: ["gmail", "calendar"],
      purpose: "Gmail and Google Calendar: read, send and schedule (sign in with Google)",
    };
    expect(describeConnection(google)).toBe(
      "google: not connected: /login google (or /login google read: reading only) · Gmail and Google Calendar: read, send and schedule (sign in with Google)",
    );
    const on = {
      ...google,
      connected: true,
      method: "google",
      label: "ada@example.com",
      purpose: "Gmail (read, send, drafts) and Google Calendar (read, edit)",
    };
    expect(describeConnection(on)).toBe(
      "google: connected (Google sign-in, ada@example.com) · Gmail (read, send, drafts) and Google Calendar (read, edit)",
    );
  });

  it("asks for the user's own client when none is set up, without opening anything", async () => {
    const open = vi.fn();
    const googleSignIn = vi.fn();
    const result = await signInWithGoogle(
      {
        startGoogleSignIn: async () => ({
          login_id: null,
          url: null,
          needs_client: true,
          message: "Google needs your own OAuth client first.",
        }),
        googleSignIn,
      },
      { open, ...instant },
    );
    expect(result).toEqual({
      ok: false,
      needsClient: true,
      text: "Google needs your own OAuth client first.",
    });
    expect(open).not.toHaveBeenCalled();
    expect(googleSignIn).not.toHaveBeenCalled();
  });

  it("opens Google's page, waits, and reports what was allowed", async () => {
    const replies = [
      { status: "pending" as const, message: null },
      { status: "connected" as const, message: "Connected Google as ada@example.com." },
    ];
    const startGoogleSignIn = vi.fn(async () => GOOGLE_STARTED);
    const open = vi.fn();
    const result = await signInWithGoogle(
      {
        startGoogleSignIn,
        googleSignIn: async () => replies.shift() ?? { status: "pending", message: null },
      },
      { open, access: "read", ...instant },
    );
    expect(startGoogleSignIn).toHaveBeenCalledWith("read");
    expect(open).toHaveBeenCalledWith(GOOGLE_STARTED.url);
    expect(result).toEqual({ ok: true, text: "Connected Google as ada@example.com." });
  });

  it("says why it did not connect", async () => {
    const failed = await signInWithGoogle(
      {
        startGoogleSignIn: async () => GOOGLE_STARTED,
        googleSignIn: async () => ({
          status: "failed",
          message: "The Google sign-in was cancelled.",
        }),
      },
      { open: () => {}, ...instant },
    );
    expect(failed).toEqual({ ok: false, text: "The Google sign-in was cancelled." });
    const expired = await signInWithGoogle(
      {
        startGoogleSignIn: async () => GOOGLE_STARTED,
        googleSignIn: async () => {
          throw new GatewayError("gone", 404);
        },
      },
      { open: () => {}, ...instant },
    );
    expect(expired.text).toBe("That Google sign-in expired. Start again: /login google");
  });
});

const TAVILY_STARTED = { login_id: "t1", url: "http://127.0.0.1:8787/auth/tavily/t1" };

describe("signInWithTavily", () => {
  const start = { startTavilySignIn: async () => TAVILY_STARTED };

  it("opens Tavily's page, waits, and reports what happened", async () => {
    const replies = [
      { status: "pending" as const, message: null },
      { status: "connected" as const, message: "Signed in with Tavily." },
    ];
    const open = vi.fn();
    const result = await signInWithTavily(
      {
        ...start,
        tavilySignIn: async () => replies.shift() ?? { status: "pending", message: null },
      },
      { open, ...instant },
    );
    expect(open).toHaveBeenCalledWith(TAVILY_STARTED.url);
    expect(result).toEqual({ ok: true, text: "Signed in with Tavily." });
  });

  it("says why it did not connect", async () => {
    const failed = await signInWithTavily(
      { ...start, tavilySignIn: async () => ({ status: "failed", message: "Cancelled." }) },
      { open: () => {}, ...instant },
    );
    expect(failed).toEqual({ ok: false, text: "Cancelled." });
    const expired = await signInWithTavily(
      {
        ...start,
        tavilySignIn: async () => {
          throw new GatewayError("gone", 404);
        },
      },
      { open: () => {}, ...instant },
    );
    expect(expired.text).toBe("That Tavily sign-in expired. Start again: /login tavily");
  });
});

const GITHUB_STARTED = {
  login_id: "gh1",
  verification_url: "https://github.com/login/device",
  user_code: "ABCD-1234",
  interval: 5,
  expires_in: 900,
};

describe("GitHub accounts", () => {
  it("names browser sign-in and token fallback only when OAuth is configured", () => {
    const fallbackOnly = {
      ...base,
      provider: "github",
      methods: ["api_key"],
      models: [],
      tools: ["github"],
      purpose: "repositories, pull requests and issues",
    };
    expect(describeConnection(fallbackOnly)).toBe(
      "github: not connected: /login github · repositories, pull requests and issues",
    );
    const oauthReady = { ...fallbackOnly, methods: ["github", "api_key"] };
    expect(describeConnection(oauthReady)).toBe(
      "github: not connected: /login github (or /login github token) · repositories, pull requests and issues",
    );
    const signedIn = { ...oauthReady, connected: true, method: "github", label: "octocat" };
    expect(describeConnection(signedIn)).toBe(
      "github: connected (GitHub sign-in, octocat) · repositories, pull requests and issues",
    );
    const unusable = { ...signedIn, problem: "Set ENZO_GITHUB_CLIENT_ID and restart Enzo." };
    expect(describeConnection(unusable)).toBe(
      "github: connected (GitHub sign-in, octocat) · repositories, pull requests and issues\n" +
        "  Set ENZO_GITHUB_CLIENT_ID and restart Enzo.",
    );
  });

  it("displays code and link before opening browser, respects server interval, and polls", async () => {
    const order: string[] = [];
    const replies = [
      { status: "pending" as const, message: null },
      { status: "connected" as const, message: "Connected GitHub as octocat." },
    ];
    const sleep = vi.fn(async () => {});
    const result = await signInWithGitHub(
      {
        startGitHubSignIn: async () => GITHUB_STARTED,
        gitHubSignIn: async () => replies.shift() ?? { status: "pending", message: null },
      },
      {
        waiting: (started) => {
          order.push(`wait:${started.user_code}:${started.verification_url}`);
        },
        open: (url) => {
          order.push(`open:${url}`);
        },
        sleep,
      },
    );
    expect(order).toEqual([
      "wait:ABCD-1234:https://github.com/login/device",
      "open:https://github.com/login/device",
    ]);
    expect(sleep).toHaveBeenCalledWith(5000);
    expect(result).toEqual({ ok: true, text: "Connected GitHub as octocat." });
  });

  describe("in one click (ADR 0127)", () => {
    const url = "http://127.0.0.1:8787/auth/github/gh1";
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const left = "Signed in to GitHub as octocat. One step left.";
    const started = {
      login_id: "gh1",
      url,
      verification_url: "",
      user_code: "",
      interval: 1,
      expires_in: 1230,
    };
    type Status = {
      status: "pending" | "connected" | "failed";
      message: string | null;
      install_url?: string | null;
    };
    const choosing: Status = { status: "pending", message: left, install_url: choose };

    it("opens GitHub's page, says once that repositories are next, and never opens them twice", async () => {
      const replies: Status[] = [
        { status: "pending", message: null, install_url: null },
        choosing,
        choosing,
        { status: "connected", message: "Signed in to GitHub as octocat.", install_url: null },
      ];
      const start = vi.fn(async () => started);
      const opened: string[] = [];
      const said: string[] = [];
      const result = await signInWithGitHub(
        { startGitHubSignIn: start, gitHubSignIn: async () => replies.shift() as Status },
        {
          open: (u) => void opened.push(u),
          choosing: (message, u) => void said.push(`${message} ${u}`),
          ...instant,
        },
      );
      expect(start).toHaveBeenCalledWith(true);
      expect(opened).toEqual([url]);
      expect(said).toEqual([`${left} ${choose}`]);
      expect(result).toEqual({ ok: true, text: "Signed in to GitHub as octocat." });
    });

    it("keeps the sign-in when the user leaves the repositories for later", async () => {
      const stop = new AbortController();
      const opened: string[] = [];
      const result = await signInWithGitHub(
        {
          startGitHubSignIn: async () => started,
          gitHubSignIn: async () => choosing,
          cancelGitHubSignIn: async () => ({ ...choosing, status: "connected" }),
        },
        {
          signal: stop.signal,
          open: (u) => void opened.push(u),
          choosing: () => stop.abort(),
          ...instant,
        },
      );
      expect(result).toEqual({ ok: true, text: left, repositoriesUrl: choose });
      expect(opened).toEqual([url]);
    });

    it("asks for a code when the browser can't come back, and takes one when Enzo gives it", async () => {
      const start = vi.fn(async () => GITHUB_STARTED);
      const done = async (): Promise<Status> => ({ status: "connected", message: "In." });
      const client = { startGitHubSignIn: start, gitHubSignIn: done };
      await signInWithGitHub(client, { code: true, ...instant });
      expect(start).toHaveBeenLastCalledWith(false);
      const opened: string[] = [];
      await signInWithGitHub(client, { open: (u) => void opened.push(u), ...instant });
      expect(start).toHaveBeenLastCalledWith(true);
      expect(opened).toEqual(["https://github.com/login/device"]);
    });
  });

  it("reports failed, expired, timed out or cancelled sign-in", async () => {
    const failed = await signInWithGitHub(
      {
        startGitHubSignIn: async () => GITHUB_STARTED,
        gitHubSignIn: async () => ({ status: "failed", message: "Access denied." }),
      },
      { ...instant },
    );
    expect(failed).toEqual({ ok: false, text: "Access denied." });

    const expired = await signInWithGitHub(
      {
        startGitHubSignIn: async () => GITHUB_STARTED,
        gitHubSignIn: async () => {
          throw new GatewayError("gone", 404);
        },
      },
      { ...instant },
    );
    expect(expired.text).toBe("That GitHub sign-in expired. Start again: /login github");

    const slow = await signInWithGitHub(
      {
        startGitHubSignIn: async () => GITHUB_STARTED,
        gitHubSignIn: async () => ({ status: "pending", message: null }),
      },
      { timeoutMs: 0, ...instant },
    );
    expect(slow.text).toBe("The GitHub sign-in timed out. Start again: /login github");

    const stop = new AbortController();
    stop.abort();
    const cancelled = await signInWithGitHub(
      {
        startGitHubSignIn: async () => GITHUB_STARTED,
        gitHubSignIn: async () => ({ status: "pending", message: null }),
      },
      { signal: stop.signal, ...instant },
    );
    expect(cancelled.text).toBe("GitHub sign-in cancelled.");
  });
});

describe("signing in to an MCP server (ADR 0098)", () => {
  const started = { login_id: "l1", url: "http://127.0.0.1:8787/auth/mcp/l1" };
  const preview = { name: "notes", label: "Notes", tools: [] };

  it("opens the link, waits, and hands back the attempt with the tools it found", async () => {
    const replies = [
      { status: "pending" as const, message: null, preview: null },
      { status: "connected" as const, message: null, preview },
    ];
    const open = vi.fn();
    const waiting = vi.fn();
    const result = await signInToConnector(
      {
        connectorSignIn: async () =>
          replies.shift() ?? { status: "pending", message: null, preview: null },
      },
      async () => started,
      { open, waiting, ...instant },
    );
    expect(open).toHaveBeenCalledWith(started.url);
    expect(waiting).toHaveBeenCalledWith(started.url);
    expect(result).toEqual({ ok: true, loginId: "l1", preview });
  });

  it("says why it did not connect, and never throws", async () => {
    const failed = await signInToConnector(
      {
        connectorSignIn: async () => ({
          status: "failed",
          message: "This server needs a client registered by hand; use a key for now",
          preview: null,
        }),
      },
      async () => started,
      instant,
    );
    expect(failed).toEqual({
      ok: false,
      text: "This server needs a client registered by hand; use a key for now",
    });
    const refused = await signInToConnector(
      { connectorSignIn: async () => ({ status: "pending", message: null, preview: null }) },
      async () => {
        throw new GatewayError("sign in first", 422);
      },
      instant,
    );
    expect(refused).toEqual({ ok: false, text: "sign in first" });
  });
});
