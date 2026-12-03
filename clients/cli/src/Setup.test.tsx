import { describe, expect, it, mock } from "bun:test";
import type { ProviderConnection, TelegramStatus } from "@enzo/sdk";
import { pairingCode, tour } from "./setup.ts";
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
  telegramOf,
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
 * unless told otherwise, and the Telegram bot pairs with code 123456.
 */
function firstRun(over: Partial<Client> = {}, mac = false) {
  const rows = [
    row("anthropic", { models: ["claude-sonnet-5-5"] }),
    row("openai", { models: ["gpt-6.2-sol"], methods: ["api_key", "chatgpt"] }),
    row("tavily", { tools: ["web_search"] }),
    row("github", { tools: ["github"] }),
    row("google", { tools: ["gmail", "calendar"], methods: ["google"] }),
    row("telegram"),
  ];
  let bot: TelegramStatus = telegramOf({ connected: false, bot: null, state: "off" });
  const connectNow = (provider: string, method = "api_key") => {
    const r = rows.find((x) => x.provider === provider);
    if (r) Object.assign(r, { connected: true, method });
  };
  const connect = mock(async (provider: string, _key: string) => {
    connectNow(provider);
    // Like the bridge: "connecting" until getMe answers, then the bot has its name.
    if (provider === "telegram") bot = telegramOf({ state: "connecting", bot: null });
    return { replaced: null };
  });
  const pairTelegram = mock(async (code: string, _zone?: string) => {
    if (code !== "123456") throw new Error("/telegram/pair failed: HTTP 409: That code is wrong.");
    bot = telegramOf({ paired: true, owner: "Ana (@ana)" });
    return bot;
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
    telegram: async () => {
      const now = bot;
      if (bot.state === "connecting") bot = telegramOf();
      return now;
    },
    pairTelegram,
    ...over,
  });
  return { client, rows, connect, pairTelegram, finishSetup, connectNow };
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
    expect(first).toContain("step 1 of 5"); // no Mac step off a Mac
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
    const google = await until(s, "Gmail and Google Calendar (optional)");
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
    const steps = await until(s, "Gmail and Google Calendar (optional)");
    // The link a user must open is whole, on a line of its own, at 80 columns.
    expect(
      lines(steps).some((l) => l.trim() === "https://console.cloud.google.com/projectcreate"),
    ).toBe(true);
    expect(steps).toContain("Desktop app");
    await pick(s, "Sign in with Google");
    await until(s, "Paste your Google OAuth client file (hidden)");
    await paste(s, '{"installed":{"client_id":"x"}}');
    await press(s, "RETURN");
    const ok = await until(s, "✓ Google: Gmail works. Google Calendar works.", 5000);
    expect(ok).not.toContain("client_id");
    expect(setGoogleClient.mock.calls[0]?.[0]).toBe('{"installed":{"client_id":"x"}}');
  });

  it("connects a Telegram bot, then pairs it with the code the bot sent", async () => {
    const { client, connect, pairTelegram } = firstRun();
    await using s = await screen(client, { ready: "Set up Enzo", width: 80, height: 40 });
    for (const _ of [1, 2, 3, 4]) await pick(s, "Skip");
    const tg = await until(s, "Telegram (optional)");
    expect(tg).toContain("https://t.me/BotFather");
    await pick(s, "Paste my bot token");
    await until(s, "Paste your Telegram bot token (hidden)");
    await paste(s, "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");
    await press(s, "RETURN");
    await until(s, "✓ Connected @enzo_test_bot. Now open it in Telegram and send /start");
    await until(s, "Type that code here.");
    expect(connect.mock.calls[0]?.[0]).toBe("telegram");
    await enter(s, "654321");
    await until(s, "That code is wrong.");
    await until(s, "Send /start to your bot again for a new code.");
    await pick(s, "Type the code from my bot");
    await enter(s, "/telegram pair 123456");
    await until(s, "✓ Paired: Enzo answers Ana (@ana) on Telegram, and no one else.");
    expect(pairTelegram.mock.calls.at(-1)?.[0]).toBe("123456");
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
    expect(await until(s, "step 1 of 6")).toContain("○ Mac");
    for (const _ of [1, 2, 3, 4, 5]) await pick(s, "Skip");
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
  it("reads the pairing code typed alone or as the whole command", () => {
    expect(pairingCode("123456")).toBe("123456");
    expect(pairingCode(" /telegram pair 654321 ")).toBe("654321");
    expect(pairingCode("12345")).toBeNull();
    expect(pairingCode("pair 1234567")).toBeNull();
  });

  it("suggests what fits what was connected, at most six", () => {
    const none = tour({ google: false, github: false, telegram: null, mac: false });
    expect(none).toHaveLength(4);
    const all = tour({
      google: true,
      github: true,
      telegram: telegramOf({ paired: true }),
      mac: true,
    });
    expect(all).toHaveLength(6);
    expect(all.slice(0, 5)).toEqual([
      "What needs a reply in my inbox today?",
      "What's on my calendar tomorrow?",
      "Are my open pull requests passing CI?",
      "Every weekday at 8, send me my day's plan on Telegram.",
      "Open Notes and start a shopping list for the weekend.",
    ]);
  });
});
