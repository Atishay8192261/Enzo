import { describe, expect, it, mock } from "bun:test";
import {
  type Disconnected,
  GatewayError,
  type GitHubSignInStatus,
  type ProviderConnection,
} from "@enzo/sdk";
import { act } from "react";
import {
  COMMAND_LIST,
  peopleReply,
  privacyReply,
  scheduledReply,
  trackedReply,
  watchesReply,
  workflowsReply,
} from "./commands.ts";
import { Picker } from "./Picker.tsx";
import {
  arrow,
  BRAINS,
  CONNECTIONS,
  CONVERSATION,
  enter,
  fakeClient,
  gone,
  lines,
  memory,
  mount,
  paste,
  press,
  screen,
  sender,
  settle,
  type,
  until,
} from "./testing.tsx";

describe("empty lists", () => {
  it("never break a sentence in the middle: the terminal wraps it to its own width", () => {
    const replies = [
      watchesReply([]),
      scheduledReply([]),
      peopleReply({ people: [], file: null }),
      trackedReply([]),
      privacyReply([]),
    ];
    for (const reply of replies) {
      for (const line of String(reply).split("\n")) {
        expect(line).toMatch(/[.:”)]$/); // each line ends a sentence
      }
    }
    const flow = {
      name: "compare-products",
      title: "Compare products",
      version: 1,
      about: "Compares product pages.",
      usage: "/run compare-products <links>",
      needs: null,
    };
    const footer =
      String(workflowsReply([flow] as never, []))
        .split("\n")
        .at(-1) ?? "";
    expect(footer).toBe(
      "Or just ask Enzo, like “compare these kettles: …”. /runs shows a run's steps; /workflows stop stops one.",
    );
  });
});

describe("the slash-command list (#34)", () => {
  it("typing / lists every command with what it does, and filters as you type", async () => {
    await using s = await screen(fakeClient());
    await type(s, "/");
    const all = await until(s, "/connections");
    for (const name of ["/login", "/logout", "/models", "/model ", "/new"]) {
      expect(all).toContain(name);
    }
    const n = COMMAND_LIST.length;
    expect(all).toContain(` 1/${n} `); // more below: the list scrolls with the selection
    for (let i = 0; i < n - 1; i++) await arrow(s, "down");
    expect(await until(s, ` ${n}/${n} `)).toContain("/quit");
    expect(all).toContain("↑↓ choose · tab complete · enter run · esc close");
    await type(s, "lo");
    const filtered = await until(s, "/logout [provider]");
    expect(filtered).toContain("/login [provider|chatgpt]");
    expect(filtered).toContain("your ChatGPT plan, Google, or a key (hidden)"); // whole
    const rows = lines(filtered).filter((l) => l.trim().startsWith("│ /"));
    expect(rows.map((l) => l.trim().split(/\s+/)[1])).toEqual(["/login", "/logout", "/logins"]);
  });

  it("Tab completes, then the arguments are listed: /login offers each account", async () => {
    await using s = await screen(fakeClient());
    await type(s, "/lo");
    await until(s, "/logout");
    await press(s, "TAB");
    const args = await until(s, "your ChatGPT plan pays, no key needed");
    expect(args).toContain("❯ /login ");
    expect(args).toContain("anthropic");
    expect(args).toContain("connected · anthropic · API key");
    expect(args).toContain("xai");
  });

  it("Enter runs the chosen line; Up/Down choose; Esc closes the list", async () => {
    const chooseBrain = mock(async (_id: string, _choice: string | null) => {});
    const createConversation = mock(
      async (_kind?: string, _title?: string, _brain?: string | null, _temporary?: boolean) =>
        CONVERSATION,
    );
    const send = sender();
    await using s = await screen(fakeClient({ chooseBrain, createConversation, send }));
    await type(s, "/model ");
    const list = await until(s, "smart routing across your accounts");
    expect(list).toContain("claude-sonnet");
    expect(list).toContain("needs /login xai"); // grok can't answer until xai is connected
    await arrow(s, "down"); // auto → fast
    await press(s, "RETURN");
    await until(s, "No connected account has a fast model yet.");
    await type(s, "/model b");
    await until(s, "any balanced model: everyday default");
    await press(s, "RETURN");
    await until(s, "Model: any balanced model");
    // A fresh chat holds the choice, and is created with it by its first message (#57).
    expect(chooseBrain).not.toHaveBeenCalled();
    await enter(s, "hello");
    await until(s, "◆ enzo");
    expect(createConversation.mock.calls).toEqual([["main", undefined, "balanced", false]]);
    await type(s, "/");
    await until(s, "/connections");
    await press(s, "ESCAPE");
    await gone(s, "/connections");
    expect(s.captureCharFrame()).toContain("❯ /"); // what was typed stays
  });

  it("/open with something that is not a chat says so, not a raw HTTP error", async () => {
    const conversation = async (id: string) => {
      if (id !== "999") return CONVERSATION;
      throw new GatewayError(
        "/conversations/999 failed: HTTP 422: path.conversation_id: Input should be a valid UUID",
        422,
      );
    };
    await using s = await screen(fakeClient({ conversation }));
    await enter(s, "hello"); // a chat with a message: the opening screen shows no notices
    await until(s, "you");
    await enter(s, "/open 999");
    const frame = await until(s, "That chat isn't there: it may have been deleted.");
    expect(frame).not.toContain("HTTP 422");
  });

  it("an error on a chat with no messages yet still shows on the opening screen", async () => {
    const conversation = async (id: string) => {
      if (id !== "999") return CONVERSATION;
      throw new Error("/conversations/999 failed: Enzo could not open it");
    };
    await using s = await screen(fakeClient({ conversation }));
    await enter(s, "/open 999");
    const frame = await until(s, "Enzo could not open it");
    expect(frame).toContain("your personal agent"); // still the opening screen
  });

  it("/logout and /check only offer accounts that are connected", async () => {
    await using s = await screen(fakeClient());
    await type(s, "/logout ");
    const frame = await until(s, "anthropic · API key");
    const list = lines(frame).filter((l) => l.includes("│ "));
    expect(list.some((l) => l.includes("xai"))).toBe(false);
  });

  it("/logout with nothing connected says so instead of an empty list", async () => {
    const none = CONNECTIONS.map((c) => ({ ...c, connected: false }));
    await using s = await screen(fakeClient({ connections: async () => none }));
    await enter(s, "/logout");
    const frame = await until(s, "No account is connected, so there is nothing to disconnect.");
    expect(frame).not.toContain("Nothing matches");
    expect(frame).not.toContain("Disconnect an account");
  });

  it("a whole command typed out runs as typed: /model alone opens the model picker", async () => {
    const chooseBrain = mock(async (_id: string, _choice: string | null) => {});
    // An open chat (`enzo --continue`): the choice is saved on it right away.
    await using s = await screen(fakeClient({ chooseBrain }), { start: "last" });
    await enter(s, "/model");
    const picker = await until(s, "Choose a model");
    expect(picker).toContain("Routing");
    expect(picker).toContain("balanced models");
    await type(s, "sonnet"); // the picker filters as you type
    await until(s, /claude-sonnet/);
    await press(s, "RETURN");
    await until(s, "Model: claude-sonnet (claude-sonnet-5-5)");
    expect(chooseBrain.mock.calls).toEqual([["c1", "claude-sonnet"]]);
  });
});

describe("the command palette (#35)", () => {
  it("Ctrl+P lists everything Enzo can do; typing filters; Enter runs it", async () => {
    await using s = await screen(fakeClient());
    await press(s, "p", { ctrl: true });
    const palette = await until(s, "Type to filter");
    for (const label of [
      "New chat",
      "Choose a model",
      "Connect an account",
      "Copy the last reply",
    ]) {
      expect(palette).toContain(label);
    }
    await type(s, "connect");
    const filtered = await settle(s);
    expect(filtered).toContain("Connect an account");
    expect(filtered).not.toContain("Copy the last reply");
    await press(s, "RETURN");
    const accounts = await until(s, "your ChatGPT plan pays, no key needed");
    expect(accounts).toContain("Connect an account"); // a picker of accounts
    await press(s, "ESCAPE");
    await gone(s, "your ChatGPT plan pays, no key needed");
  });

  it("a long label is cut at its column with …, never run into its description", async () => {
    const choices = [{ label: "x".repeat(40), description: "what it does", value: "/x" }];
    await using s = await mount(
      <Picker title="Test" choices={choices} onPick={() => {}} onClose={() => {}} />,
      { width: 80, height: 12 },
      "what it does",
    );
    const row = lines(s.captureCharFrame()).find((l) => l.includes("what it does")) ?? "";
    expect(row).toMatch(/x{20,27}… +what it does/);
    expect(row).not.toMatch(/x{29}/);
  });

  it("Esc closes the palette and nothing runs", async () => {
    const onQuit = mock(() => {});
    await using s = await screen(fakeClient(), { onQuit });
    await press(s, "p", { ctrl: true });
    await until(s, "Type to filter");
    await press(s, "ESCAPE");
    await gone(s, "Type to filter");
    await type(s, "still here");
    await until(s, "❯ still here"); // the input has the keys again
    expect(onQuit).not.toHaveBeenCalled();
  });
});

describe("command output (#36)", () => {
  it("each command shows under its own echo, as a card, not as loose text", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/models");
    const catalog = await until(s, "balanced (everyday default):");
    expect(catalog).toContain("╭─ /models");
    expect(catalog).toContain("★ claude-sonnet (claude-sonnet-5-5)");
    expect(catalog).toContain("grok (grok-4.7) · cost unknown · needs /login xai");
  });

  it("/help keeps each wrapped description under its own column", async () => {
    await using s = await screen(fakeClient(), { width: 80, height: 80 });
    await enter(s, "/help");
    const frame = await until(s, "commands and keys");
    const rows = lines(frame);
    const long = rows.findIndex((l) => l.includes("/scheduled "));
    const first = rows[long] ?? "";
    const next = rows[long + 1] ?? "";
    const column = first.indexOf("your reminders, scheduled tasks");
    expect(column).toBeGreaterThan(0);
    // the wrapped rest starts under the description, never back at the left edge
    expect(next.slice(0, column).replace(/[│\s]/g, "")).toBe("");
    expect(next.slice(column).trim().length).toBeGreaterThan(0);
    expect(frame).toContain("ctrl+d, or type exit");
    expect(frame).toContain("\\ then enter"); // a new line that works in any terminal (#58)
    expect(frame).toContain("y or n, then enter"); // how to answer a card (#55)
  });

  it("unknown commands and wrong arguments say what to type", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/brains");
    await until(s, "Unknown command: /brains. Type / to see the commands.");
    await enter(s, "/model ghost");
    await until(s, "Unknown model: ghost. See /models.");
    await enter(s, "/model grok");
    await until(s, "grok needs your xai account: /login xai");
  });
});

describe("accounts", () => {
  const KEY = "fake-xai-000000000000";

  it("logs in at a hidden prompt: the key is never drawn", async () => {
    const connect = mock(async () => ({ replaced: null }));
    await using s = await screen(fakeClient({ connect }));
    await enter(s, "/login xai");
    await until(s, "Paste your xai API key (hidden)");
    let frames = "";
    await type(s, KEY);
    frames += await until(s, `${KEY.length} characters`);
    await press(s, "RETURN");
    frames += await until(s, "Connected xai.");
    expect(connect).toHaveBeenCalledWith("xai", KEY);
    expect(frames).not.toContain(KEY);
    expect(frames).not.toContain("fake-xai");
    await until(s, "Message Enzo"); // back to chat
  });

  it("says why an account takes a key, and where to get one", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/login xai");
    await until(s, "so it takes a key.");
    await until(s, "│ https://console.x.ai");
  });

  it("takes a bracketed paste of a key and trims the newline", async () => {
    const connect = mock(async () => ({ replaced: null }));
    await using s = await screen(fakeClient({ connect }));
    await enter(s, "/login xai");
    await until(s, "(hidden)");
    await paste(s, `${KEY}\n`);
    const frame = await until(s, `${KEY.length} characters`);
    expect(frame).not.toContain(KEY);
    expect(frame).not.toContain("[Pasted"); // the chat input never saw it
    await press(s, "RETURN");
    await until(s, "Connected xai.");
    expect(connect).toHaveBeenCalledWith("xai", KEY);
  });

  it("Esc or Ctrl+C cancels a login without saving", async () => {
    const connect = mock(async () => ({ replaced: null }));
    const onQuit = mock(() => {});
    await using s = await screen(fakeClient({ connect }), { onQuit });
    await enter(s, "/login xai");
    await until(s, "(hidden)");
    await type(s, "abc");
    await until(s, "3 characters");
    await press(s, "ESCAPE");
    await until(s, "Login cancelled. Nothing was saved.");
    await enter(s, "/login xai");
    await until(s, "(hidden)");
    await press(s, "c", { ctrl: true });
    await gone(s, "(hidden)");
    expect(connect).not.toHaveBeenCalled();
    expect(onQuit).not.toHaveBeenCalled(); // Ctrl+C at the key prompt cancels, it doesn't quit
  });

  it("shows the provider's refusal and never the key", async () => {
    const connect = mock(() =>
      Promise.reject(new Error("/connections/xai failed: HTTP 422: xai rejected this key")),
    );
    await using s = await screen(fakeClient({ connect }));
    await enter(s, "/login xai");
    await until(s, "(hidden)");
    await type(s, KEY);
    await press(s, "RETURN");
    const frame = await until(s, "xai rejected this key");
    expect(frame).not.toContain(KEY);
  });

  it("a refused command says why, without the request or its HTTP status (#93)", async () => {
    const grantProject = mock(() =>
      Promise.reject(
        new Error("/projects failed: HTTP 422: Enzo does not work in ~: pick a project folder"),
      ),
    );
    await using s = await screen(fakeClient({ grantProject }));
    await enter(s, "/projects add ~");
    const frame = await until(s, "Enzo does not work in ~: pick a project folder");
    expect(frame).not.toContain("HTTP 422");
    expect(frame).not.toContain("failed:");
  });

  it("/login google asks for the user's own client, hidden, then signs in", async () => {
    const SETUP = "https://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/google.md";
    const FILE =
      '{"installed": {"client_id": "1-x.apps.googleusercontent.com", "client_secret": "not-a-secret"}}';
    const opened: string[] = [];
    let clientSet = false;
    const setGoogleClient = mock(async (_file: string) => {
      clientSet = true;
    });
    const startGoogleSignIn = mock(async (_access?: "full" | "read") =>
      clientSet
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
            message: `Google needs your own OAuth client first: a one-time setup.\n${SETUP}`,
          },
    );
    await using s = await screen(fakeClient({ setGoogleClient, startGoogleSignIn }), {
      width: 120,
      openUrl: async (url) => {
        opened.push(url);
      },
    });
    await enter(s, "/login google read");
    const asked = await until(s, "Paste your client ID + secret (hidden)");
    expect(lines(asked).some((l) => l.includes(`│ ${SETUP}`))).toBe(true); // the link stays whole
    expect(opened).toEqual([]); // nothing opens before there is a client
    await paste(s, FILE);
    const frame = await until(s, "characters");
    expect(frame).not.toContain("not-a-secret");
    await press(s, "RETURN");
    await until(s, "Connected Google as ada@example.com", 5000);
    expect(setGoogleClient).toHaveBeenCalledWith(FILE.replace(/\s+/g, ""));
    expect(startGoogleSignIn.mock.calls.map((c) => c[0])).toEqual(["read", "read"]);
    expect(opened).toEqual(["http://127.0.0.1:8787/auth/google/g1"]);
  });

  it("/login google signs in at once with the app Enzo ships, and says what Google shows", async () => {
    const opened: string[] = [];
    const google = {
      provider: "google",
      connected: false,
      method: null,
      connected_at: null,
      methods: ["google"],
      models: [],
      tools: ["gmail"],
      purpose: null,
      label: null,
      sign_in_app: "enzo" as const,
    };
    let done = false;
    const forgetGoogleClient = mock(async () => {});
    await using s = await screen(
      fakeClient({
        connections: async () => [google],
        forgetGoogleClient,
        googleSignIn: async () =>
          done
            ? { status: "connected" as const, message: "Connected Google as ada@example.com." }
            : { status: "pending" as const, message: null },
      }),
      { openUrl: async (url) => void opened.push(url) },
    );
    await enter(s, "/login google");
    const frame = await until(s, "/login google own");
    expect(frame.replace(/[\s│]+/g, " ")).toContain("Google hasn't reviewed Enzo yet");
    expect(opened).toEqual(["http://127.0.0.1:8787/auth/google/g1"]);
    done = true;
    await until(s, "Connected Google as ada@example.com.");
    await enter(s, "/login google own");
    await until(s, "Your own Google setup takes about 2 minutes");
    expect(forgetGoogleClient).not.toHaveBeenCalled();
  });

  it("/login google takes the client ID, then the secret, pasted one after the other", async () => {
    const setGoogleClient = mock(async (_client: string) => {});
    const startGoogleSignIn = mock(async () => ({
      login_id: null,
      url: null,
      needs_client: true,
      message: "Google needs a sign-in app of your own first.",
    }));
    await using s = await screen(fakeClient({ setGoogleClient, startGoogleSignIn }), {
      width: 80,
    });
    await enter(s, "/login google");
    const asked = await until(s, "Paste your client ID + secret (hidden)");
    expect(asked).toContain("Enter saves · Esc cancels"); // the whole line fits 80 columns
    await paste(s, "1-x.apps.googleusercontent.com\n");
    await paste(s, " GOCSPX-not-a-real-secret\n");
    const frame = await until(s, "characters");
    expect(frame).not.toContain("GOCSPX");
    await press(s, "RETURN");
    await until(s, "Google needs a sign-in app of your own first.");
    expect(setGoogleClient).toHaveBeenCalledWith(
      "1-x.apps.googleusercontent.comGOCSPX-not-a-real-secret",
    );
  });

  it("/check google says what was checked live", async () => {
    const checkConnection = mock(async () => ({
      ok: true,
      detail: "Gmail works. Google Calendar works. Allowed: Gmail (read, send, drafts).",
    }));
    await using s = await screen(fakeClient({ checkConnection }), { width: 120 });
    await enter(s, "/check google");
    await until(s, "google: Gmail works. Google Calendar works.");
    expect(checkConnection).toHaveBeenCalledWith("google");
  });

  it("/logout google says whether Google removed Enzo's access", async () => {
    let answer: Disconnected["remote_sign_out"] = "confirmed";
    const disconnect = mock(async () => ({
      method: "google",
      label: "ada@example.com",
      remote_sign_out: answer,
      remote_failure: answer === "not_confirmed" ? ("refused" as const) : null,
    }));
    await using s = await screen(fakeClient({ disconnect }), { width: 160 });
    await enter(s, "/logout google");
    await until(
      s,
      "Signed out of Google (ada@example.com). Google removed Enzo's access to Gmail and Calendar.",
    );
    answer = "already_ended";
    await enter(s, "/logout google");
    await until(s, "Google said that sign-in had already ended.");
    answer = "not_confirmed";
    await enter(s, "/logout google");
    const frame = await until(s, "refused the request). To be sure");
    expect(lines(frame).some((l) => l.includes("│ https://myaccount.google.com/connections"))).toBe(
      true,
    );
  });

  it("refuses keys typed on the command line and unknown providers", async () => {
    const connect = mock(async () => ({ replaced: null }));
    await using s = await screen(fakeClient({ connect }));
    await enter(s, `/login xai ${KEY}`);
    const frame = await until(s, "Never type a key on the command line");
    expect(frame).not.toContain(KEY);
    await enter(s, "/login ghost");
    await until(s, "Unknown provider: ghost. Providers: anthropic, xai");
    expect(connect).not.toHaveBeenCalled();
  });

  it("signs in with ChatGPT, keeps the link whole, and the opening screen stops asking (#36)", async () => {
    const opened: string[] = [];
    let polls = 0;
    let signedIn = false;
    const startChatGPTSignIn = mock(async (_newAccount: boolean) => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/chatgpt/l1",
    }));
    const offline = CONNECTIONS.map((c) => ({ ...c, connected: false, method: null }));
    const client = fakeClient({
      startChatGPTSignIn,
      connections: async () =>
        signedIn
          ? [
              ...offline,
              {
                provider: "openai",
                connected: true,
                method: "chatgpt",
                connected_at: "2026-11-20T09:00:00Z",
                methods: ["api_key", "chatgpt"],
                models: ["gpt-6.2-sol"],
                tools: [],
                purpose: null,
                label: "ada@example.com",
              },
            ]
          : offline,
      chatGPTSignIn: async () => {
        polls += 1;
        signedIn = polls >= 2;
        return {
          status: signedIn ? ("connected" as const) : ("pending" as const),
          message: signedIn ? "Signed in with ChatGPT as ada@example.com." : null,
          first_time: signedIn,
          usage_url: "https://chatgpt.com/settings/usage",
        };
      },
    });
    await using s = await screen(client, {
      openUrl: async (url) => {
        opened.push(url);
      },
    });
    await until(s, "No model account is connected yet");
    await enter(s, "/login chatgpt");
    const waiting = await until(s, "Finish signing in with ChatGPT in your browser");
    expect(opened).toEqual(["http://127.0.0.1:8787/auth/chatgpt/l1"]);
    // Whole on one line, so a click or a copy gets all of it.
    expect(lines(waiting).some((l) => l.includes("│ http://127.0.0.1:8787/auth/chatgpt/l1"))).toBe(
      true,
    );
    const frame = await until(s, "You're using your ChatGPT plan", 5000);
    expect(frame).toContain("ada@example.com");
    expect(lines(frame).some((l) => l.includes("│ https://chatgpt.com/settings/usage"))).toBe(true);
    const after = await until(s, "ChatGPT plan (ada@example.com)"); // the status bar knows
    expect(after).not.toContain("No model account is connected yet");
    expect(startChatGPTSignIn).toHaveBeenCalledWith(false);
  });

  it("explains a ChatGPT sign-in that did not finish", async () => {
    const client = fakeClient({
      chatGPTSignIn: async () => ({
        status: "failed" as const,
        message: "The ChatGPT sign-in was cancelled, so nothing was connected.",
        first_time: false,
        usage_url: "https://chatgpt.com/settings/usage",
      }),
    });
    await using s = await screen(client);
    await enter(s, "/login chatgpt");
    await until(s, "sign-in was cancelled", 5000);
  });

  it("signing out of ChatGPT says whether OpenAI ended the session, with the link whole", async () => {
    let answer: Disconnected = {
      method: "chatgpt",
      label: "ada@example.com",
      remote_sign_out: "confirmed",
      remote_failure: null,
    };
    const disconnect = mock(async () => answer);
    await using s = await screen(fakeClient({ disconnect }), { width: 120 });
    await enter(s, "/logout openai");
    await until(s, "Signed out of ChatGPT (ada@example.com). OpenAI ended the session.");
    answer = { ...answer, remote_sign_out: "not_confirmed", remote_failure: "unavailable" };
    await enter(s, "/logout openai");
    const frame = await until(s, "(OpenAI could not be reached)");
    expect(frame).not.toContain("key was deleted"); // #47: there was no key
    expect(lines(frame).some((l) => l.includes("│ https://chatgpt.com/settings/usage"))).toBe(true);
    answer = { method: null, label: null, remote_sign_out: null, remote_failure: null };
    await enter(s, "/logout openai");
    await until(s, "Already signed out: openai is not connected.");
  });

  it("/login github with Enzo's app opens the page where the user chooses repositories", async () => {
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const opened: string[] = [];
    const client = fakeClient({
      connections: async () => [
        ...CONNECTIONS,
        {
          provider: "github",
          connected: false,
          method: null,
          connected_at: null,
          methods: ["github", "api_key"],
          models: [],
          tools: ["github"],
          purpose: null,
          label: null,
        },
      ],
      startGitHubSignIn: mock(async () => ({
        login_id: "gh1",
        verification_url: "https://github.com/login/device",
        user_code: "ABCD-1234",
        interval: 0.001,
        expires_in: 900,
      })),
      gitHubSignIn: mock(async () => ({
        status: "connected" as const,
        message: "Signed in to GitHub as octocat. One step left.",
        install_url: choose,
      })),
    });
    await using s = await screen(client, {
      width: 120,
      openUrl: async (url) => {
        opened.push(url);
      },
    });
    await enter(s, "/login github");
    const done = await until(s, "One step left.", 5000);
    expect(lines(done).some((l) => l.includes(choose))).toBe(true);
    expect(opened).toEqual(["https://github.com/login/device", choose]);
  });

  it("/login github opens GitHub's page, waits for the repositories, and has a code as the way on", async () => {
    const url = "http://127.0.0.1:8787/auth/github/gh1";
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const opened: string[] = [];
    let now: GitHubSignInStatus = { status: "pending", message: null, install_url: null };
    const start = mock(async (browser?: boolean) =>
      browser
        ? {
            login_id: "gh1",
            url,
            verification_url: "",
            user_code: "",
            interval: 0.01,
            expires_in: 1230,
          }
        : {
            login_id: "gh2",
            url: null,
            verification_url: "https://github.com/login/device",
            user_code: "ABCD-1234",
            interval: 0.01,
            expires_in: 900,
          },
    );
    const client = fakeClient({
      connections: async () => [
        ...CONNECTIONS,
        {
          provider: "github",
          connected: false,
          method: null,
          connected_at: null,
          methods: ["github", "api_key"],
          models: [],
          tools: ["github"],
          purpose: null,
          label: null,
          one_click: true,
        },
      ],
      startGitHubSignIn: start,
      gitHubSignIn: async () => now,
    });
    const ssh = process.env.SSH_CONNECTION;
    delete process.env.SSH_CONNECTION;
    try {
      await using s = await screen(client, {
        width: 120,
        openUrl: async (u) => {
          opened.push(u);
        },
      });
      await enter(s, "/login github");
      const waiting = await until(s, "Finish signing in with GitHub in your browser");
      expect(lines(waiting).some((l) => l.includes(`│ ${url}`))).toBe(true); // a line of its own
      expect(waiting).toContain("/login github code");
      for (let i = 0; i < 20 && opened.length === 0; i++) await settle(s, 10);
      expect(opened).toEqual([url]);

      now = { status: "pending", message: "Signed in. One step left.", install_url: choose };
      const next = await until(s, "One step left.");
      expect(lines(next).some((l) => l.includes(`│ ${choose}`))).toBe(true);
      now = { status: "connected", message: "Signed in to GitHub as ada.", install_url: null };
      await until(s, "Signed in to GitHub as ada.");
      expect(opened).toEqual([url]); // the browser was on that page already

      now = { status: "pending", message: null, install_url: null };
      await enter(s, "/login github code");
      await until(s, "ABCD-1234");
      expect(start.mock.calls.map(([browser]) => browser)).toEqual([true, false]);
      await press(s, "ESCAPE");

      process.env.SSH_CONNECTION = "10.0.0.2 50000 10.0.0.1 22";
      await enter(s, "/login github"); // over SSH the browser is on another computer
      for (let i = 0; i < 50 && start.mock.calls.length < 3; i++) await settle(s, 10);
      expect(start.mock.calls.at(-1)).toEqual([false]);
    } finally {
      if (ssh === undefined) delete process.env.SSH_CONNECTION;
      else process.env.SSH_CONNECTION = ssh;
    }
  });

  it("/login github displays code and link beforehand, opens browser, retains link, and supports /login github token", async () => {
    const opened: string[] = [];
    let resolvePoll: (v: {
      status: "pending" | "connected" | "failed";
      message: string | null;
    }) => void = () => {};
    let polling = false;
    let signedIn = false;
    const ghBase: ProviderConnection = {
      provider: "github",
      connected: false,
      method: null,
      connected_at: null,
      methods: ["github", "api_key"],
      models: [],
      tools: ["github"],
      purpose: "repositories, pull requests and issues",
      label: null,
    };
    const client = fakeClient({
      connections: async () => [
        ...CONNECTIONS,
        signedIn ? { ...ghBase, connected: true, method: "github", label: "octocat" } : ghBase,
      ],
      startGitHubSignIn: mock(async () => ({
        login_id: "gh1",
        verification_url: "https://github.com/login/device",
        user_code: "ABCD-1234",
        interval: 0.001,
        expires_in: 900,
      })),
      gitHubSignIn: () =>
        new Promise((resolve) => {
          resolvePoll = resolve;
          polling = true;
        }),
    });
    await using s = await screen(client, {
      width: 120,
      openUrl: async (url) => {
        opened.push(url);
      },
    });
    await enter(s, "/login github");
    const waiting = await until(s, "ABCD-1234");
    expect(lines(waiting).some((l) => l.includes("│ https://github.com/login/device"))).toBe(true);
    for (let i = 0; i < 20 && opened.length === 0; i++) await settle(s, 10);
    expect(opened).toEqual(["https://github.com/login/device"]);
    expect(s.captureCharFrame()).toContain("https://github.com/login/device");

    // An answer before the first poll would go nowhere.
    for (let i = 0; i < 100 && !polling; i++) await settle(s, 10);
    signedIn = true;
    resolvePoll({ status: "connected", message: "Connected GitHub as octocat." });
    await until(s, "Connected GitHub as octocat.", 5000);
    await until(s, "GitHub (octocat)");

    // Token fallback remains available via /login github token.
    const connect = mock(async () => ({ replaced: null }));
    await using s2 = await screen(
      fakeClient({
        connect,
        connections: async () => [...CONNECTIONS, ghBase],
      }),
      { width: 120 },
    );
    await enter(s2, "/login github token");
    await until(s2, "Paste your GitHub token (hidden)");
    await paste(s2, "ghp-fake-000000000000");
    await press(s2, "RETURN");
    await until(s2, "Connected github.");
    expect(connect).toHaveBeenCalledWith("github", "ghp-fake-000000000000");
  });

  it("/login tavily signs in in the browser, and /login tavily key still takes a key", async () => {
    const tavily = {
      provider: "tavily",
      connected: false,
      method: null,
      connected_at: null,
      methods: ["tavily", "api_key"],
      models: [],
      tools: ["web_search"],
      purpose: "optional: raises web search limits (search works without it)",
      label: null,
    };
    const client = fakeClient({ connections: async () => [tavily] });
    await using s = await screen(client);
    await enter(s, "/login tavily");
    await until(s, "Signed in with Tavily: web search uses your account's limits now.", 5000);
    expect(client.startTavilySignIn).toHaveBeenCalledTimes(1);
    await enter(s, "/login tavily key");
    await until(s, "Paste your tavily API key (hidden)");
    expect(client.startTavilySignIn).toHaveBeenCalledTimes(1);
  });

  it("/login github falls back to token prompt when only api_key is configured, and /logout github is honest", async () => {
    const startGitHubSignIn = mock(async () => ({
      login_id: "gh1",
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 5,
      expires_in: 900,
    }));
    const ghFallback: ProviderConnection = {
      provider: "github",
      connected: false,
      method: null,
      connected_at: null,
      methods: ["api_key"],
      models: [],
      tools: ["github"],
      purpose: null,
      label: null,
    };
    let answer: Disconnected = {
      method: "github",
      label: "octocat",
      remote_sign_out: "not_confirmed",
      remote_failure: null,
    };
    const disconnect = mock(async () => answer);
    await using s = await screen(
      fakeClient({
        startGitHubSignIn,
        disconnect,
        connections: async () => [...CONNECTIONS, ghFallback],
      }),
      { width: 140 },
    );
    await enter(s, "/login github");
    await until(s, "Paste your GitHub token (hidden)");
    expect(startGitHubSignIn).not.toHaveBeenCalled();
    await press(s, "ESCAPE");
    await until(s, "Login cancelled.");

    await enter(s, "/logout github");
    const frame = await until(s, "Enzo had no way to ask GitHub");
    expect(frame).toContain("Authorized GitHub Apps");
    expect(frame).toContain("Installed GitHub Apps");
    expect(lines(frame).some((l) => l.includes("│ https://github.com/settings/applications"))).toBe(
      true,
    );
    answer = {
      method: "github",
      label: "octocat",
      remote_sign_out: "confirmed",
      remote_failure: null,
    };
    await enter(s, "/logout github");
    await until(s, "Signed out of GitHub (octocat). GitHub removed Enzo's access.");
  });

  it("a key that replaces the ChatGPT sign-in says how that sign-in ended", async () => {
    const connect = mock(async () => ({
      replaced: {
        method: "chatgpt",
        label: "ada@example.com",
        remote_sign_out: "confirmed" as const,
        remote_failure: null,
      },
    }));
    const openai = {
      ...CONNECTIONS[0],
      provider: "openai",
      method: "chatgpt",
      methods: ["chatgpt", "api_key"],
      label: "ada@example.com",
    } as ProviderConnection;
    const connections = async () => [...CONNECTIONS, openai];
    await using s = await screen(fakeClient({ connect, connections }), { width: 120 });
    await enter(s, "/login openai");
    await until(s, "(hidden)");
    await type(s, "fake-key-000000000000");
    await press(s, "RETURN");
    await until(s, "Signed out of ChatGPT (ada@example.com). OpenAI ended the session.");
  });

  it("lists, checks and disconnects", async () => {
    const disconnect = mock(async () => ({
      method: "api_key",
      label: null,
      remote_sign_out: null,
      remote_failure: null,
    }));
    const checkConnection = mock(async () => ({ ok: false, detail: "xai rejected this key" }));
    await using s = await screen(fakeClient({ disconnect, checkConnection }), { height: 50 });
    await enter(s, "/connections");
    await until(s, "anthropic: connected (API key, since 2026-11-17) · claude-opus-5-5");
    await until(s, "xai: not connected: /login xai · grok-4.7");
    await enter(s, "/check xai");
    await until(s, "xai: xai rejected this key");
    await enter(s, "/logout xai");
    await until(s, "Disconnected xai. Its API key was deleted from this computer.");
    expect(disconnect).toHaveBeenCalledWith("xai");
  });

  it("/new starts a fresh chat on the opening screen and remembers it", async () => {
    let n = 0;
    const createConversation = mock(async () => ({ ...CONVERSATION, id: `c${++n}` }));
    const mem = memory();
    const client = fakeClient({
      createConversation,
      messages: async () => [{ role: "user", parts: [{ type: "text", text: "earlier question" }] }],
    });
    await using s = await screen(client, { memory: mem, ready: "earlier question", start: "last" });
    await enter(s, "/new");
    const frame = await until(s, "your personal agent");
    expect(frame).not.toContain("earlier question");
    expect(mem.get()).toBe(`c${n}`);
  });

  for (const typed of ["new", "ne"]) {
    it(`/${typed} typed faster than the screen redraws runs /new, not the first command (#56)`, async () => {
      const client = fakeClient({
        messages: async () => [
          { role: "user", parts: [{ type: "text", text: "earlier question" }] },
        ],
      });
      await using s = await screen(client, { ready: "earlier question", start: "last" });
      await type(s, "/"); // the list of commands opens, /login highlighted
      await act(async () => {
        // The rest and Enter arrive before the next redraw, as from a paste or a macro.
        await s.mockInput.typeText(typed);
        s.mockInput.pressEnter();
      });
      const frame = await until(s, "your personal agent");
      expect(frame).not.toContain("earlier question");
      expect(frame).not.toContain("/login");
    });
  }

  it("a model that needs an account is dimmed in the picker, with how to connect it", async () => {
    await using s = await screen(fakeClient({ brains: async () => BRAINS }));
    await enter(s, "/model");
    const picker = await until(s, "Choose a model");
    expect(picker).toContain("needs /login xai");
  });
});

describe("/scheduled", () => {
  it("says a reminder paused in the app is paused, not when it comes", () => {
    const reminder = {
      id: 3,
      kind: "reminder",
      text: "Stretch",
      next: "Mon 4 Jan 09:00",
      schedule: "every day at 09:00",
      stop_when: null,
      status: "paused",
    };
    const reply = String(scheduledReply([reminder] as never));
    expect(reply).toContain("• paused · Stretch");
    expect(reply).not.toContain("Mon 4 Jan");
  });
});
