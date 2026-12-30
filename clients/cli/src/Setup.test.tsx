import { describe, expect, it, mock } from "bun:test";
import type { ProviderConnection } from "@enzo/sdk";
import { tour } from "./setup.ts";
import {
  arrow,
  type Client,
  enter,
  fakeClient,
  lines,
  paste,
  press,
  screen,
  settle,
  type,
  until,
} from "./testing.tsx";

const KEY = "sk-test-aaaaaaaaaaaaaaaaaaaaaaaa";

function row(provider: string, more: Partial<ProviderConnection> = {}): ProviderConnection {
  return {
    provider,
    connected: false,
    method: null,
    connected_at: null,
    methods: ["api_key"],
    models: [],
    tools: [],
    purpose: null,
    label: null,
    ...more,
  };
}

/**
 * A gateway where nothing is set up yet: connecting marks an account connected, checks pass
 * unless told otherwise.
 */
function firstRun(over: Partial<Client> = {}, mac = false) {
  const rows = [
    row("anthropic", { models: ["claude-sonnet-5-5"] }),
    row("openai", { models: ["gpt-6.2-sol"], methods: ["api_key", "chatgpt"] }),
    row("tavily", { tools: ["web_search"] }),
    row("github", { tools: ["github"] }),
    row("google", { tools: ["gmail", "calendar"], methods: ["google"] }),
  ];
  const connectNow = (provider: string, method = "api_key") => {
    const r = rows.find((x) => x.provider === provider);
    if (r) Object.assign(r, { connected: true, method });
  };
  const connect = mock(async (provider: string, _key: string) => {
    connectNow(provider);
    return { replaced: null };
  });
  const finishSetup = mock(async () => ({
    done: true,
    finished_at: "2026-12-03T10:00:00Z",
    mac,
  }));
  const client = fakeClient({
    setup: async () => ({ done: false, finished_at: null, mac }),
    finishSetup,
    connections: async () => rows.map((r) => ({ ...r })),
    connect,
    checkConnection: async (provider: string) => ({
      ok: true,
      detail: provider === "google" ? "Gmail works. Google Calendar works." : null,
    }),
    ...over,
  });
  return { client, rows, connect, finishSetup, connectNow };
}

const pick = async (s: Awaited<ReturnType<typeof screen>>, label: string) => {
  const frame = await until(s, label);
  const line = lines(frame).find((l) => new RegExp(`\\d\\. ${label}`).test(l)) ?? "";
  const number = /(\d)\. /.exec(line)?.[1];
  if (!number) throw new Error(`no numbered choice "${label}" on screen:\n${frame}`);
  await type(s, number);
};

describe("guided setup (ADR 0048)", () => {
  it("opens on the very first start, connects a model key with a check, and never draws it", async () => {
    const { client, connect } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    const first = await until(s, "Your model account");
    expect(first).toContain("step 1 of 4"); // no Mac step off a Mac
    expect(first).toContain("1. Sign in with ChatGPT");
    expect(first).toContain("Claude API key");
    expect(first).toContain("Skip for now");
    await pick(s, "Claude API key");
    const prompt = await until(s, "Paste your Claude API key (hidden)");
    expect(prompt).toContain("https://platform.claude.com/settings/keys");
    await paste(s, KEY);
    await press(s, "RETURN");
    const checked = await until(s, "✓ Claude key: it works.");
    expect(checked).not.toContain(KEY);
    expect(checked).not.toContain("sk-test");
    expect(connect.mock.calls[0]).toEqual(["anthropic", KEY]);
    expect(checked).toContain("✓ Model");
    await pick(s, "Next step");
    await until(s, "Web search (optional)");
  });

  it("signs in to Tavily in the browser when Enzo can, with no key to copy (ADR 0114)", async () => {
    const { client, rows, connectNow } = firstRun();
    const search = rows.find((r) => r.provider === "tavily");
    if (search) search.methods = ["tavily", "api_key"];
    client.tavilySignIn = async () => {
      connectNow("tavily", "tavily");
      return { status: "connected", message: "Signed in with Tavily." };
    };
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    await pick(s, "Skip for now");
    const step = await until(s, "Web search (optional)");
    expect(step).toContain("1. Sign in with Tavily");
    expect(step).not.toContain("copy your API key");
    await pick(s, "Paste my Tavily key"); // the other way still says where a key is
    expect(await until(s, "Paste your Tavily API key (hidden)")).toContain("app.tavily.com");
    await press(s, "ESCAPE");
    await until(s, "Cancelled. Nothing was saved.");
    await pick(s, "Sign in with Tavily");
    await until(s, "✓ Tavily: it works.", 5000);
  });

  it("a failed check says what to fix, and offers try again or skip", async () => {
    const connect = mock(async () => {
      throw new Error("/connections/tavily failed: HTTP 422: tavily rejected this key");
    });
    const { client } = firstRun({ connect });
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await pick(s, "Skip for now");
    await pick(s, "Paste my Tavily key");
    await paste(s, KEY);
    await press(s, "RETURN");
    const failed = await until(s, "✗ tavily rejected this key");
    expect(failed).not.toContain("HTTP 422");
    expect(failed).toContain("Copy the whole key again from app.tavily.com");
    expect(failed).toContain("1. Try again");
    await type(s, "1");
    await until(s, "Paste your Tavily API key (hidden)");
    await press(s, "ESCAPE");
    await until(s, "Cancelled. Nothing was saved.");
    await pick(s, "Skip");
    const google = await until(s, "Gmail, Google Calendar and Drive (optional)");
    expect(google).toContain("– Model");
    expect(google).toContain("– Search");
  });

  it("checks an account that is already connected as soon as its step opens", async () => {
    const checkConnection = mock(async (provider: string) =>
      provider === "anthropic"
        ? { ok: true, detail: null }
        : { ok: false, detail: "could not check the key with github (connection)" },
    );
    const { client, connectNow } = firstRun({ checkConnection });
    connectNow("anthropic");
    connectNow("github");
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await until(s, "✓ Claude key: it works.");
    await pick(s, "Next step");
    await pick(s, "Skip"); // search
    await pick(s, "Skip"); // google
    const gh = await until(s, "✗ GitHub: could not check the key with github (connection)");
    expect(gh).toContain("Commit statuses: Read");
    expect(checkConnection.mock.calls.map((c) => c[0])).toEqual(["anthropic", "github"]);
    // Fixed outside Enzo: the saved account is checked again, without connecting again.
    await pick(s, "Try again");
    for (let i = 0; i < 100 && checkConnection.mock.calls.length < 3; i++) await settle(s, 20);
    expect(checkConnection.mock.calls.map((c) => c[0])).toEqual(["anthropic", "github", "github"]);
  });

  it("signs in with ChatGPT and checks the plan", async () => {
    const opened: string[] = [];
    const checkConnection = mock(async (_provider: string) => ({ ok: true, detail: null }));
    const { client, connectNow } = firstRun({
      checkConnection,
      chatGPTSignIn: async () => {
        connectNow("openai", "chatgpt");
        return {
          status: "connected" as const,
          message: "Signed in with ChatGPT as ada@example.com.",
          first_time: true,
          usage_url: "https://chatgpt.com/settings/usage",
        };
      },
    });
    await using s = await screen(client, {
      ready: "Set up Enzo",
      openUrl: async (url) => void opened.push(url),
    });
    await pick(s, "Sign in with ChatGPT");
    await until(s, "✓ ChatGPT plan: it works.", 5000);
    expect(opened).toEqual(["http://127.0.0.1:8787/auth/chatgpt/l1"]);
    expect(checkConnection.mock.calls.at(-1)?.[0]).toBe("openai");
  });

  it("Esc stops waiting for a browser sign-in, and says so on screen", async () => {
    const { client, rows } = firstRun({
      chatGPTSignIn: async () => ({
        status: "pending" as const,
        message: null,
        first_time: false,
        usage_url: "",
      }),
      gitHubSignIn: async () => ({ status: "pending" as const, message: null }),
    });
    const gh = rows.find((r) => r.provider === "github");
    if (gh) gh.methods = ["github", "api_key"];
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    await pick(s, "Sign in with ChatGPT");
    await until(s, "Finish signing in with ChatGPT in your browser");
    await until(s, "esc cancel the sign-in");
    await press(s, "ESCAPE");
    await until(s, "Cancelled. Nothing was changed.");
    expect(client.cancelChatGPTSignIn).toHaveBeenCalledTimes(1); // ended in Enzo too
    await pick(s, "Skip for now"); // the choices are back, and the old wait never returns
    await pick(s, "Skip");
    await pick(s, "Skip");
    await pick(s, "Continue with GitHub");
    await until(s, "Enter this code on GitHub:");
    await press(s, "ESCAPE");
    await until(s, "Cancelled. Nothing was changed.");
    expect(client.cancelGitHubSignIn).toHaveBeenCalledTimes(1);
  });

  it("a sign-in that cannot start says why, without the request behind it", async () => {
    const { client } = firstRun({
      startChatGPTSignIn: async () => {
        throw new Error("/connections/chatgpt/sign-in failed: HTTP 502: OpenAI did not answer");
      },
    });
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    await pick(s, "Sign in with ChatGPT");
    const failed = await until(s, "✗ OpenAI did not answer");
    expect(failed).not.toContain("HTTP 502");
  });

  it("asks for a key in good English", async () => {
    const { client } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    await pick(s, "OpenAI API key");
    await until(s, "Make your OpenAI API key at:");
    await type(s, "s");
    await until(s, "• 1 character");
    expect(await until(s, "1 character")).not.toContain("1 characters");
  });

  it("says why Gemini takes a key, and which kind, before one is pasted", async () => {
    const { client, rows } = firstRun();
    const like = rows.find((r) => r.models.length > 0);
    if (!like) throw new Error("no model account");
    rows.push({ ...like, provider: "gemini", methods: ["api_key"], models: ["gemini-helium"] });
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 34 });
    await pick(s, "Gemini API key");
    const shown = await until(s, "Make your Gemini API key at:");
    expect(shown.replace(/\s+/g, " ")).toContain(
      "with a free key, Google may read what Enzo sends",
    );
    expect(shown).toContain("https://aistudio.google.com/apikey");
  });

  it("signs in to GitHub in one click in setup, then waits for the repositories", async () => {
    const url = "http://127.0.0.1:8787/auth/github/gh1";
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const opened: string[] = [];
    let now = { status: "pending" as "pending" | "connected", message: null as string | null };
    let page: string | null = null;
    const { client, rows, connectNow } = firstRun({
      startGitHubSignIn: async () => ({
        login_id: "gh1",
        url,
        verification_url: "",
        user_code: "",
        interval: 0.01,
        expires_in: 1230,
      }),
      gitHubSignIn: async () => ({ ...now, install_url: page }),
    });
    const gh = rows.find((r) => r.provider === "github");
    if (gh) gh.methods = ["github", "api_key"];
    await using s = await screen(client, {
      ready: "Set up Enzo",
      width: 100,
      height: 40,
      openUrl: async (u) => {
        opened.push(u);
      },
    });
    for (const skip of ["Skip for now", "Skip", "Skip"]) await pick(s, skip);
    await pick(s, "Continue with GitHub");
    const waiting = await until(s, "Finish signing in with GitHub in your browser");
    expect(waiting).toContain(url);
    expect(waiting).not.toContain("Enter this code");
    page = choose;
    now = { status: "pending", message: "Signed in. One step left." };
    expect(await until(s, "One step left.")).toContain(choose);
    connectNow("github", "github");
    page = null;
    now = { status: "connected", message: "Signed in to GitHub as octocat." };
    await until(s, "✓ GitHub: it works.", 5000);
    expect(opened).toEqual([url]);
  });

  it("offers Continue with GitHub in setup when configured, shows code and link before opening browser, and keeps PAT fallback", async () => {
    const opened: string[] = [];
    let resolvePoll: (v: {
      status: "pending" | "connected" | "failed";
      message: string | null;
    }) => void = () => {};
    const { client, rows, connectNow } = firstRun({
      gitHubSignIn: () =>
        new Promise((resolve) => {
          resolvePoll = resolve;
        }),
    });
    const gh = rows.find((r) => r.provider === "github");
    if (gh) gh.methods = ["github", "api_key"];

    await using s = await screen(client, {
      ready: "Set up Enzo",
      width: 80,
      height: 40,
      openUrl: async (url) => {
        opened.push(url);
      },
    });
    await pick(s, "Skip for now"); // model
    await pick(s, "Skip"); // search
    await pick(s, "Skip"); // google
    const step = await until(s, "1. Continue with GitHub");
    expect(step).toContain("2. Paste my GitHub token");
    await pick(s, "Continue with GitHub");
    const waiting = await until(s, "ABCD-1234");
    expect(waiting).toContain("https://github.com/login/device");
    expect(opened).toEqual(["https://github.com/login/device"]);

    connectNow("github", "github");
    resolvePoll({ status: "connected", message: "Connected GitHub as octocat." });
    const ok = await until(s, "✓ GitHub: it works.", 5000);
    expect(ok).toContain("✓ GitHub");

    // PAT fallback remains available even when OAuth is configured.
    const patRun = firstRun();
    const gh2 = patRun.rows.find((r) => r.provider === "github");
    if (gh2) gh2.methods = ["github", "api_key"];
    await using s2 = await screen(patRun.client, { ready: "Set up Enzo", width: 80, height: 40 });
    await pick(s2, "Skip for now");
    await pick(s2, "Skip");
    await pick(s2, "Skip");
    await until(s2, "1. Continue with GitHub");
    await pick(s2, "Paste my GitHub token");
    const patPrompt = await until(s2, "Paste your GitHub token (hidden)");
    expect(patPrompt).toContain("https://github.com/settings/personal-access-tokens/new");
    await paste(s2, "ghp-fake-000000000000");
    await press(s2, "RETURN");
    await until(s2, "✓ GitHub: it works.", 5000);
    expect(patRun.connect.mock.calls[0]).toEqual(["github", "ghp-fake-000000000000"]);
  });

  it("walks through the Google client file, then signs in and shows what Google allowed", async () => {
    const setGoogleClient = mock(async (_file: string) => {});
    let hasClient = false;
    const { client, connectNow } = firstRun({
      setGoogleClient: mock(async (file: string) => {
        hasClient = true;
        await setGoogleClient(file);
      }),
      startGoogleSignIn: mock(async () =>
        hasClient
          ? {
              login_id: "g1",
              url: "http://127.0.0.1:8787/auth/google/g1",
              needs_client: false,
              message: null,
            }
          : {
              login_id: null,
              url: null,
              needs_client: true,
              message: "Google needs your own client",
            },
      ),
      googleSignIn: async () => {
        connectNow("google", "google");
        return { status: "connected" as const, message: "Connected Google as ada@example.com." };
      },
    });
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 40 });
    await pick(s, "Skip for now");
    await pick(s, "Skip");
    const steps = await until(s, "Gmail, Google Calendar and Drive (optional)");
    // The link a user must open is whole, on a line of its own, at 80 columns.
    expect(
      lines(steps).some(
        (l) =>
          l.trim() === "https://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/google.md",
      ),
    ).toBe(true);
    expect(steps).toContain("Desktop app");
    expect(steps).toContain("No redirect URL");
    // Google refuses its MCP servers to a client without this box (2026-12-11).
    expect(steps).toContain("AI-powered agent");
    await pick(s, "Sign in with Google");
    await until(s, "Paste your client ID and secret (hidden)");
    await paste(s, '{"installed":{"client_id":"x"}}');
    await press(s, "RETURN");
    const ok = await until(s, "✓ Google: Gmail works. Google Calendar works.", 5000);
    expect(ok).not.toContain("client_id");
    expect(setGoogleClient.mock.calls[0]?.[0]).toBe('{"installed":{"client_id":"x"}}');
  });

  it("on a Mac, checks the permissions like doctor and opens System Settings", async () => {
    let allowed = false;
    const opened: string[] = [];
    const desktopPermissions = mock(async () => ({
      ok: allowed,
      checks: [
        allowed
          ? { ok: true, line: "Screen Recording: allowed (Terminal)" }
          : {
              ok: false,
              line: "Screen Recording is off: in System Settings → …, turn on Terminal",
            },
        { ok: true, line: "Accessibility: allowed (Terminal)" },
      ],
    }));
    const { client } = firstRun({ desktopPermissions }, true);
    await using s = await screen(client, {
      ready: "Set up Enzo",
      width: 80,
      height: 40,
      openUrl: async (url) => void opened.push(url),
    });
    expect(await until(s, "step 1 of 5")).toContain("○ Mac");
    for (const _ of [1, 2, 3, 4]) await pick(s, "Skip");
    const off = await until(s, "✗ Screen Recording is off");
    expect(off).toContain("Accessibility: allowed");
    expect(off).toContain("If you just turned them on: quit Enzo");
    expect(off).not.toContain("Enzo may use your Mac's apps");
    expect(off).toContain("● Mac");
    expect(off).not.toContain("✗ ✗");
    await pick(s, "Open Screen Recording settings");
    expect(opened).toEqual([
      "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    ]);
    allowed = true;
    await pick(s, "Check again");
    expect(await until(s, "✓ Enzo may use your Mac's apps.")).toContain("✓ Mac");
  });

  it("ends with a tour matched to what was connected, remembers it, and opens the chat", async () => {
    const { client, finishSetup, connectNow } = firstRun();
    connectNow("anthropic");
    connectNow("google", "google");
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await until(s, "✓ Claude key: it works.");
    await pick(s, "Next step");
    await pick(s, "Skip");
    await until(s, "✓ Google: Gmail works.");
    await press(s, "ESCAPE"); // skip the rest
    const end = await until(s, "You're set up");
    expect(end).toContain("What needs a reply in my inbox today?");
    expect(end).not.toContain("pull requests"); // GitHub was skipped
    expect(end).toContain("✓ Model");
    expect(end).toContain("○ GitHub"); // not visited: no mark
    expect(end).toContain("/about edit"); // standing instructions are offered (ADR 0061)
    expect(finishSetup).not.toHaveBeenCalled();
    await press(s, "RETURN");
    await until(s, "Message Enzo");
    expect(finishSetup).toHaveBeenCalledTimes(1);
  });

  it("fits the tour to what was set up before too, even when its step was skipped", async () => {
    const { client, connectNow } = firstRun();
    connectNow("github");
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await press(s, "ESCAPE");
    const end = await until(s, "Try asking Enzo");
    expect(end).toContain("Are my open pull requests passing CI?");
    expect(end).not.toContain("inbox");
  });

  it("says Enzo cannot reply yet when no model account was connected", async () => {
    const { client } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await press(s, "ESCAPE");
    const end = await until(s, "Almost there");
    expect(end).toContain("Enzo needs a model account to reply");
  });

  it("goes straight to the chat once finished; enzo setup and /setup run it again", async () => {
    await using chat = await screen(fakeClient());
    expect(chat.captureCharFrame()).not.toContain("Set up Enzo");
    await enter(chat, "/setup");
    await until(chat, "Your model account");

    await using again = await screen(fakeClient(), { setup: "now", ready: "Set up Enzo" });
    await until(again, "Your model account");
  });

  it("draws no chat before the gateway says whether setup runs (no flash of the chat)", async () => {
    let answer: (s: { done: boolean; finished_at: string | null; mac: boolean }) => void = () => {};
    const setup = mock(
      () => new Promise<Awaited<ReturnType<Client["setup"]>>>((r) => (answer = r)),
    );
    await using s = await screen(fakeClient({ setup }), { ready: "" });
    for (let i = 0; i < 100 && setup.mock.calls.length === 0; i++) await settle(s, 20);
    await settle(s, 200);
    expect(s.captureCharFrame()).not.toContain("Message Enzo");
    answer({ done: false, finished_at: null, mac: false });
    await until(s, "Your model account");
  });

  it("leaves the chat as it was: nothing typed in setup lands there, Ctrl+C still clears", async () => {
    const onQuit = mock(() => {});
    const { client } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", onQuit });
    await pick(s, "Skip for now");
    await pick(s, "Skip"); // search: typed keys must not reach the chat's input
    await press(s, "ESCAPE");
    await until(s, "Try asking Enzo");
    await press(s, "RETURN");
    await until(s, "❯ Message Enzo");
    await type(s, "oops");
    await until(s, "❯ oops");
    await press(s, "c", { ctrl: true });
    await until(s, "❯ Message Enzo");
    expect(onQuit).not.toHaveBeenCalled();
  });

  it("moves through choices with the arrows too", async () => {
    const { client } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", width: 80 });
    await until(s, "› 1. Sign in with ChatGPT");
    await arrow(s, "up"); // wraps to the last: Skip for now
    await until(s, "› 4. Skip for now");
    await press(s, "RETURN");
    await until(s, "Web search (optional)");
  });
});

describe("setup words", () => {
  it("suggests what fits what was connected, at most six", () => {
    const none = tour({ google: false, github: false, mac: false });
    expect(none).toHaveLength(4);
    const all = tour({ google: true, github: true, mac: true });
    expect(all).toHaveLength(6);
    expect(all.slice(0, 5)).toEqual([
      "What needs a reply in my inbox today?",
      "What's on my calendar tomorrow?",
      "Are my open pull requests passing CI?",
      "Open Notes and start a shopping list for the weekend.",
      "Remember that I prefer window seats and vegetarian food.",
    ]);
  });
});
