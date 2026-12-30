import type { AccountsClient } from "@enzo/chat";
import type { Disconnected, GitHubSignInStatus, ProviderConnection } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Accounts } from "./Accounts.tsx";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const KEY = "fake-xai-000000000000";

/** Press an account's Disconnect or Sign out, then say yes where it asks. */
async function leave(verb: string, question: string) {
  fireEvent.click(await screen.findByRole("button", { name: verb }));
  fireEvent.click(
    within(screen.getByRole("group", { name: question })).getByRole("button", { name: verb }),
  );
}

/** Open an account's key box: none is open until asked for. */
const openKey = async (name: string | RegExp) =>
  fireEvent.click(await screen.findByRole("button", { name }));

function row(provider: string, connected: boolean): ProviderConnection {
  return {
    provider,
    connected,
    method: connected ? "api_key" : null,
    connected_at: connected ? "2026-11-17T20:00:00Z" : null,
    methods: ["api_key"],
    models: [`${provider}-model`],
    tools: [],
    purpose: null,
    label: null,
  };
}

function fake(
  overrides: Partial<AccountsClient> = {},
  start: ProviderConnection[] = [row("anthropic", true), row("xai", false)],
): AccountsClient {
  let rows = start;
  return {
    connections: async () => rows,
    connect: vi.fn(async (provider: string) => {
      rows = rows.map((r) => (r.provider === provider ? row(provider, true) : r));
      return { replaced: null };
    }),
    disconnect: vi.fn(async (provider: string) => {
      const was = rows.find((r) => r.provider === provider);
      rows = rows.map((r) => (r.provider === provider ? row(provider, false) : r));
      return {
        method: was?.method ?? null,
        label: was?.label ?? null,
        remote_sign_out: null,
        remote_failure: null,
      };
    }),
    checkConnection: async () => ({ ok: true, detail: null }),
    cancelChatGPTSignIn: vi.fn(),
    cancelGoogleSignIn: vi.fn(),
    cancelTavilySignIn: vi.fn(),
    startChatGPTSignIn: vi.fn(async () => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/chatgpt/l1",
    })),
    chatGPTSignIn: async () => {
      rows = rows.map((r) =>
        r.provider === "openai"
          ? { ...r, connected: true, method: "chatgpt", label: "ada@example.com" }
          : r,
      );
      return {
        status: "connected" as const,
        message: "Signed in with ChatGPT as ada@example.com.",
        first_time: true,
        usage_url: "https://chatgpt.com/settings/usage",
      };
    },
    startGoogleSignIn: vi.fn(async () => ({
      login_id: "g1",
      url: "http://127.0.0.1:8787/auth/google/g1",
      needs_client: false,
      message: null,
    })),
    googleSignIn: async () => {
      rows = rows.map((r) =>
        r.provider === "google"
          ? { ...r, connected: true, method: "google", label: "ada@example.com" }
          : r,
      );
      return {
        status: "connected" as const,
        message: "Connected Google as ada@example.com: Gmail (read, send, drafts).",
      };
    },
    setGoogleClient: vi.fn(async () => {}),
    forgetGoogleClient: vi.fn(async () => {}),
    startTavilySignIn: vi.fn(async () => ({
      login_id: "t1",
      url: "http://127.0.0.1:8787/auth/tavily/t1",
    })),
    tavilySignIn: async () => {
      rows = rows.map((r) =>
        r.provider === "tavily" ? { ...r, connected: true, method: "tavily" } : r,
      );
      return { status: "connected" as const, message: "Signed in with Tavily." };
    },
    startGitHubSignIn: vi.fn(async () => ({
      login_id: "gh1",
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 0.001,
      expires_in: 900,
    })),
    gitHubSignIn: async () => {
      rows = rows.map((r) =>
        r.provider === "github" ? { ...r, connected: true, method: "github", label: "octocat" } : r,
      );
      return {
        status: "connected" as const,
        message: "Connected GitHub as octocat.",
      };
    },
    cancelGitHubSignIn: vi.fn(async () => ({
      status: "failed" as const,
      message: "GitHub sign-in cancelled.",
    })),
    ...overrides,
  };
}

function googleRow(): ProviderConnection {
  return {
    ...row("google", false),
    methods: ["google"],
    models: [],
    tools: ["gmail", "calendar"],
    purpose: "Gmail and Google Calendar: read, send and schedule (sign in with Google)",
  };
}

describe("Accounts", () => {
  it("continues with ChatGPT in a new tab and shows the signed-in account", async () => {
    const tab = { opener: {} as unknown, location: { href: "about:blank" } };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const openai = { ...row("openai", false), methods: ["chatgpt", "api_key"] };
    render(<Accounts client={fake({}, [openai])} />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with ChatGPT" }));
    expect(open).toHaveBeenCalledWith("about:blank", "_blank"); // inside the click: not blocked
    expect(tab.opener).toBeNull(); // the new tab cannot reach back into Enzo
    await waitFor(() => expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/chatgpt/l1"), {
      timeout: 3000,
    });
    await screen.findByText(/You're using your ChatGPT plan/, {}, { timeout: 3000 });
    await waitFor(() =>
      expect(
        document.querySelector('.pill.state[title^="ChatGPT plan, ada@example.com"]'),
      ).toBeTruthy(),
    );
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Manage usage" }).getAttribute("href")).toBe(
      "https://chatgpt.com/settings/usage",
    );
    open.mockRestore();
  });

  it.each([
    [
      "anthropic",
      "Claude has no sign-in for other apps",
      "https://platform.claude.com/settings/keys",
    ],
    ["xai", "xAI opens its sign-in only to chosen partners", "https://console.x.ai"],
    [
      "moonshot",
      "Kimi has no public sign-in for other apps",
      "https://platform.kimi.ai/console/api-keys",
    ],
    [
      "gemini",
      "with a free key, Google may read what Enzo sends",
      "https://aistudio.google.com/apikey",
    ],
    ["maps", "Google bills Maps to your own project", "docs/connectors/maps.md"],
  ])("says why %s takes a key, and where to get one", async (provider, why, page) => {
    render(<Accounts client={fake({}, [row(provider, false)])} />);
    await openKey(/^Connect/);
    expect(await screen.findByText(new RegExp(why))).toBeTruthy();
    const link = screen.getByRole<HTMLAnchorElement>("link", { name: "Get a key" });
    expect(link.href).toContain(page);
    expect(link.target).toBe("_blank");
  });

  it("gives no reason for a key where signing in works, and nothing once connected", async () => {
    const openai = { ...row("openai", false), methods: ["chatgpt", "api_key"] };
    render(<Accounts client={fake({}, [openai, row("xai", true)])} />);
    await openKey("Use an API key instead");
    const link = await screen.findByRole<HTMLAnchorElement>("link", { name: "Get a key" });
    expect(link.href).toBe("https://platform.openai.com/api-keys");
    expect(screen.queryByText(/so it takes a key/)).toBeNull();
  });

  it("shows no key box until one is asked for, then one at a time", async () => {
    const openai = { ...row("openai", false), methods: ["chatgpt", "api_key"] };
    const github = { ...row("github", false), methods: ["github", "api_key"] };
    // One this app has no name for yet: it works all the same.
    const all = [row("anthropic", false), openai, row("xai", false), github, row("newai", false)];
    render(<Accounts client={fake({}, all)} />);
    await screen.findByRole("button", { name: "Continue with ChatGPT" });

    expect(document.querySelectorAll("input")).toHaveLength(0);
    expect(screen.queryByText("Not connected")).toBeNull(); // its button says so
    expect(screen.queryByRole("link", { name: "Get a key" })).toBeNull();
    for (const name of ["Connect Anthropic", "Connect xAI", "Connect newai"]) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(document.querySelectorAll("input")).toHaveLength(1);
    }
    expect(screen.getByLabelText("newai API key")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use an API key instead" }));
    expect(screen.getByLabelText("openai API key")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use a token instead" }));
    expect(screen.getByLabelText("GitHub personal access token")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(document.querySelectorAll("input")).toHaveLength(0);
  });

  it("connects with a password field and clears it at once", async () => {
    const client = fake();
    render(<Accounts client={client} />);
    await openKey("Connect xAI");
    const field = await screen.findByLabelText<HTMLInputElement>("xai API key");
    expect(document.activeElement).toBe(field); // ready to paste
    expect(field.type).toBe("password");
    expect(field.autocomplete).toBe("off");
    fireEvent.change(field, { target: { value: `  ${KEY}\n` } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(field.value).toBe("");
    await screen.findByText("Connected xAI.");
    expect(client.connect).toHaveBeenCalledWith("xai", KEY);
    await waitFor(() => expect(screen.queryByLabelText("xai API key")).toBeNull());
    expect(document.body.textContent).not.toContain(KEY);
  });

  it("shows a rejected key as an alert, without the key", async () => {
    const connect = vi.fn(async () => {
      throw new Error("/connections/xai failed: HTTP 422: xai rejected this key");
    });
    render(<Accounts client={fake({ connect })} />);
    await openKey("Connect xAI");
    const field = await screen.findByLabelText("xai API key");
    fireEvent.change(field, { target: { value: KEY } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    const said = (await screen.findByRole("alert")).textContent;
    expect(said).toContain("xai rejected this key");
    expect(said).not.toContain("HTTP 422");
    expect(document.body.textContent).not.toContain(KEY);
    expect(screen.getByLabelText("xai API key")).toBeTruthy(); // still not connected
  });

  it("says when the accounts could not be read again, until they can", async () => {
    const start = fake();
    let reads = 0;
    const client = fake({
      connections: async () => {
        reads += 1;
        if (reads === 2) throw new Error("/connections failed: HTTP 502");
        return start.connections();
      },
    });
    render(<Accounts client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Check" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't load your accounts: Enzo isn't answering right now. Try again in a minute.",
    );
    // The list read before stays on screen; the next read that works clears the warning.
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(reads).toBe(3);
  });

  it("says what a check found next to the account checked, not off-screen at the top", async () => {
    const client = fake({}, [row("anthropic", true), row("xai", false), row("github", true)]);
    render(<Accounts client={client} />);
    const github = (await screen.findByText("GitHub")).closest("li");
    if (!github) throw new Error("no GitHub row");
    fireEvent.click(within(github).getByRole("button", { name: "Check" }));
    expect((await within(github).findByRole("status")).textContent).toBe(
      "GitHub: the connection works.",
    );
    expect(screen.getAllByRole("status")).toHaveLength(1);
  });

  it("checks and disconnects a connected account", async () => {
    const checkConnection = vi.fn(async () => ({
      ok: false,
      detail: "anthropic rejected this key",
    }));
    const client = fake({ checkConnection });
    render(<Accounts client={client} />);
    await waitFor(() =>
      expect(document.querySelector('.pill.state[title^="API key"]')).toBeTruthy(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Anthropic: anthropic rejected this key",
    );
    // It asks first: a key or a sign-in is not one click away from gone.
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    const ask = screen.getByRole("group", { name: "Disconnect Anthropic?" });
    expect(ask.textContent).toBe("Disconnect Anthropic? DisconnectKeep"); // the question is shown
    fireEvent.click(within(ask).getByRole("button", { name: "Keep" }));
    expect(client.disconnect).not.toHaveBeenCalled();
    await leave("Disconnect", "Disconnect Anthropic?");
    await screen.findByText("Disconnected Anthropic. Its API key was deleted from this computer.");
    expect(client.disconnect).toHaveBeenCalledWith("anthropic");
    await screen.findByRole("button", { name: "Connect Anthropic" });
  });

  it("signing out of ChatGPT says whether OpenAI ended the session (#47)", async () => {
    const signedIn = {
      ...row("openai", true),
      method: "chatgpt",
      methods: ["chatgpt", "api_key"],
      label: "ada@example.com",
    };
    const outcomes: Disconnected[] = [
      {
        method: "chatgpt",
        label: "ada@example.com",
        remote_sign_out: "not_confirmed",
        remote_failure: "unavailable",
      },
      {
        method: "chatgpt",
        label: "ada@example.com",
        remote_sign_out: "confirmed",
        remote_failure: null,
      },
    ];
    const disconnect = vi.fn(async () => outcomes.shift() as Disconnected);
    const client = fake({ disconnect }, [signedIn]);
    render(<Accounts client={client} />);
    await leave("Sign out", "Sign out of ChatGPT?");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      "Signed out of ChatGPT (ada@example.com) on this computer, but OpenAI did not confirm the sign-in ended (OpenAI could not be reached).",
    );
    expect(alert.textContent).not.toContain("key was deleted"); // there was no key
    const link = screen.getByRole("link", { name: "ChatGPT Settings → Usage" });
    expect(link.getAttribute("href")).toBe("https://chatgpt.com/settings/usage");
    await leave("Sign out", "Sign out of ChatGPT?");
    await screen.findByText("Signed out of ChatGPT (ada@example.com). OpenAI ended the session.");
  });

  describe("GitHub in one click (ADR 0127)", () => {
    const url = "http://127.0.0.1:8787/auth/github/gh1";
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const oneClick = {
      ...row("github", false),
      methods: ["github", "api_key"],
      one_click: true,
    };
    const inBrowser = {
      login_id: "gh1",
      url,
      verification_url: "",
      user_code: "",
      interval: 0.001,
      expires_in: 1230,
    };
    const withCode = {
      login_id: "gh2",
      url: null,
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 0.001,
      expires_in: 900,
    };
    const aTab = () => {
      const tab = { opener: {} as unknown, location: { href: "about:blank" }, close: vi.fn() };
      const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
      return { tab, open };
    };
    const press = async (name: string) =>
      fireEvent.click(await screen.findByRole("button", { name }));

    it("opens GitHub's page in the click, then says that repositories are next", async () => {
      const { tab, open } = aTab();
      let now: GitHubSignInStatus = { status: "pending", message: null, install_url: null };
      const start = vi.fn(async () => inBrowser);
      const client = fake({ startGitHubSignIn: start, gitHubSignIn: async () => now }, [oneClick]);
      render(<Accounts client={client} />);
      await press("Continue with GitHub");
      expect(open).toHaveBeenCalledWith("about:blank", "_blank"); // inside the click: not blocked
      await screen.findByText(/Finish signing in with GitHub in the new tab\./);
      expect(start).toHaveBeenCalledWith(true);
      expect(tab.location.href).toBe(url);
      expect(screen.queryByText(/Copy this code/)).toBeNull();

      const left = "Signed in to GitHub as octocat. One step left.";
      now = { status: "pending", message: left, install_url: choose };
      await screen.findByText(/One step left/);
      expect(screen.getByRole("link", { name: "Choose repositories" }).getAttribute("href")).toBe(
        choose,
      );
      expect(screen.getByRole("button", { name: "Not now" })).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Use a code instead" })).toBeNull();

      now = { status: "connected", message: "Signed in to GitHub as octocat.", install_url: null };
      await waitFor(() =>
        expect(screen.getByRole("status").textContent).toBe("Signed in to GitHub as octocat."),
      );
      expect(tab.close).not.toHaveBeenCalled(); // it shows Enzo's own last page
      open.mockRestore();
    });

    it("gives a code instead when the user asks for one", async () => {
      const { tab, open } = aTab();
      const start = vi.fn(async (browser?: boolean) => (browser ? inBrowser : withCode));
      const cancel = vi.fn(async () => ({
        status: "failed" as const,
        message: "GitHub sign-in cancelled.",
      }));
      const client = fake(
        {
          startGitHubSignIn: start,
          gitHubSignIn: async () => ({ status: "pending", message: null }),
          cancelGitHubSignIn: cancel,
        },
        [oneClick],
      );
      render(<Accounts client={client} />);
      await press("Continue with GitHub");
      await press("Use a code instead");
      await screen.findByText("ABCD-1234");
      expect(start.mock.calls.map(([browser]) => browser)).toEqual([true, false]);
      expect(cancel).toHaveBeenCalledWith("gh1"); // the page left open connects nothing
      expect(tab.close).not.toHaveBeenCalled(); // the browser forbids it there, with an error
      open.mockRestore();
    });

    it("shows the code, and opens no tab, where GitHub can't come back", async () => {
      const { tab, open } = aTab();
      const pending = async () => ({ status: "pending" as const, message: null });
      const start = vi.fn(async () => withCode);
      const overrides = { startGitHubSignIn: start, gitHubSignIn: pending };
      const first = render(
        <Accounts client={fake(overrides, [{ ...oneClick, one_click: false }])} />,
      );
      await press("Continue with GitHub");
      await screen.findByText("ABCD-1234");
      expect(start).toHaveBeenLastCalledWith(false);
      expect(open).not.toHaveBeenCalled();
      first.unmount();

      // Enzo said it could a moment ago and now can't: the empty tab goes, the code shows.
      render(<Accounts client={fake(overrides, [oneClick])} />);
      await press("Continue with GitHub");
      await screen.findByText("ABCD-1234");
      expect(tab.location.href).toBe("about:blank");
      open.mockRestore();
    });

    it("on another device than Enzo's computer it asks for a code", async () => {
      const { open } = aTab();
      vi.stubGlobal("location", { ...window.location, hostname: "macbook.tail1.ts.net" });
      try {
        const start = vi.fn(async () => withCode);
        const client = fake(
          {
            startGitHubSignIn: start,
            gitHubSignIn: async () => ({ status: "pending", message: null }),
          },
          [oneClick],
        );
        render(<Accounts client={client} />);
        await press("Continue with GitHub");
        await screen.findByText("ABCD-1234");
        expect(start).toHaveBeenCalledWith(false);
        expect(open).not.toHaveBeenCalled();
      } finally {
        vi.unstubAllGlobals();
        open.mockRestore();
      }
    });
  });

  it("signs in with Google in one click with the app Enzo ships (ADR 0112)", async () => {
    const tab = { opener: {} as unknown, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const client = fake({}, [{ ...googleRow(), sign_in_app: "enzo" }]);
    const finish = client.googleSignIn;
    let consented = false;
    client.googleSignIn = async (id) =>
      consented ? finish(id) : { status: "pending", message: null };
    render(<Accounts client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    expect(open).toHaveBeenCalledWith("about:blank", "_blank"); // inside the click: not blocked
    expect(tab.opener).toBeNull();
    await waitFor(() => expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/google/g1"));
    expect(screen.queryByText(/quick setup/)).toBeNull(); // nothing to set up
    // Google's warning is explained before it is met, with a way on if Google blocks the sign-in.
    expect(screen.getByRole("status").textContent).toContain("choose Advanced, then Go to Enzo");
    expect(screen.getByRole("status").textContent).toContain("use your own Google setup");
    consented = true;
    await screen.findByText(/Connected Google as ada@example.com/, {}, { timeout: 3000 });
    expect(tab.close).not.toHaveBeenCalled();
    open.mockRestore();
  });

  it("cancels a waiting sign-in: it ends in Enzo, its tab closes, and the buttons work again", async () => {
    const tab = { opener: {} as unknown, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const pending = async () => ({ status: "pending" as const, message: null });
    const cancelled = () => vi.fn(async () => ({ status: "failed" as const, message: null }));
    const client = fake(
      {
        chatGPTSignIn: pending as unknown as AccountsClient["chatGPTSignIn"],
        googleSignIn: pending,
        tavilySignIn: pending,
        cancelChatGPTSignIn: cancelled() as unknown as AccountsClient["cancelChatGPTSignIn"],
        cancelGoogleSignIn: cancelled(),
        cancelTavilySignIn: cancelled(),
      },
      [
        { ...row("openai", false), methods: ["chatgpt", "api_key"] },
        { ...googleRow(), sign_in_app: "enzo" },
        { ...row("tavily", false), models: [], methods: ["tavily", "api_key"] },
      ],
    );
    render(<Accounts client={client} />);
    for (const [name, cancel, id] of [
      ["ChatGPT", client.cancelChatGPTSignIn, "l1"],
      ["Google", client.cancelGoogleSignIn, "g1"],
      ["Tavily", client.cancelTavilySignIn, "t1"],
    ] as const) {
      tab.close.mockClear();
      const start = await screen.findByRole("button", { name: `Continue with ${name}` });
      await waitFor(() => expect(start).toHaveProperty("disabled", false));
      fireEvent.click(start);
      fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
      const said = await screen.findByText(`${name} sign-in cancelled.`);
      expect(said.closest('[role="status"]')).not.toBeNull(); // what they asked for, not an error
      expect(cancel).toHaveBeenCalledExactlyOnceWith(id);
      expect(tab.close).toHaveBeenCalledOnce();
      expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    }
    open.mockRestore();
  });

  it("signs in with Tavily in one click, keeps the key as the other way, and signs out honestly", async () => {
    const tab = { opener: {} as unknown, location: { href: "about:blank" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const client = fake(
      {
        disconnect: async () => ({
          method: "tavily",
          label: null,
          remote_sign_out: "not_confirmed",
          remote_failure: null,
        }),
      },
      [{ ...row("tavily", false), models: [], methods: ["tavily", "api_key"] }],
    );
    render(<Accounts client={client} />);
    const button = await screen.findByRole("button", { name: "Continue with Tavily" });
    expect(screen.getByRole("button", { name: "Use an API key instead" })).toBeTruthy();
    fireEvent.click(button);
    expect(open).toHaveBeenCalledWith("about:blank", "_blank"); // inside the click: not blocked
    await waitFor(() => expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/tavily/t1"));
    await screen.findByText("Signed in with Tavily.", {}, { timeout: 3000 });
    expect(screen.getByText("Connected").getAttribute("title")).toBe("Tavily sign-in");
    await leave("Sign out", "Sign out of Tavily?");
    const said = await screen.findByText(/Enzo had no way to ask Tavily/);
    expect(said.textContent).toContain("delete the key named mcp_auth_default");
    open.mockRestore();
  });

  it("offers your own Google setup, and going back to Enzo's", async () => {
    let app: "enzo" | "yours" = "yours";
    const forgetGoogleClient = vi.fn(async () => {
      app = "enzo";
    });
    const client = fake({ forgetGoogleClient });
    client.connections = async () => [{ ...googleRow(), sign_in_app: app }];
    render(<Accounts client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove your own Google setup" }));
    await screen.findByText("Your Google setup was removed from this computer.");
    expect(forgetGoogleClient).toHaveBeenCalledOnce();
    fireEvent.click(await screen.findByRole("button", { name: "Use your own Google setup" }));
    expect(screen.getByRole("form", { name: "Your Google client" })).toBeTruthy();
  });

  it("asks for a Google client when Enzo has none, then signs in", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    let clientSet = false;
    const setGoogleClient = vi.fn(async () => {
      clientSet = true;
    });
    const startGoogleSignIn = vi.fn(async () =>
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
            message:
              "Google needs your own OAuth client first.\nhttps://github.com/Atishay8192261/Enzo/blob/main/docs/connectors/google.md",
          },
    );
    const client = fake({ setGoogleClient, startGoogleSignIn }, [googleRow()]);
    const finish = client.googleSignIn;
    let consented = false;
    client.googleSignIn = async (id) =>
      consented ? finish(id) : { status: "pending", message: null };
    render(<Accounts client={client} />);
    expect(screen.queryByLabelText("google API key")).toBeNull(); // Google takes no key
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    await screen.findByText("Google needs your own OAuth client first.");
    expect(open).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Full setup guide" }).getAttribute("href")).toContain(
      "docs/connectors/google.md",
    );
    const field = screen.getByLabelText("Google OAuth client file") as HTMLInputElement;
    expect(field.type).toBe("password");
    fireEvent.change(field, { target: { value: '{"installed":{}}' } });
    fireEvent.submit(field.closest("form") as HTMLFormElement);
    expect(field.value).toBe(""); // out of the page at once
    await waitFor(() => expect(setGoogleClient).toHaveBeenCalledWith('{"installed":{}}'));
    const copy = await screen.findByRole("button", { name: "Copy sign-in link" });
    const url = "http://127.0.0.1:8787/auth/google/g1";
    expect(open).toHaveBeenCalledTimes(1); // now there is a page to open
    expect(screen.getByLabelText("Google sign-in link")).toHaveProperty("value", url);
    writeText.mockRejectedValueOnce(new Error("Clipboard blocked"));
    fireEvent.click(copy);
    await screen.findByText("Could not copy. Select and copy it by hand.");
    fireEvent.click(copy);
    await screen.findByText("Copied.");
    expect(writeText).toHaveBeenCalledWith(url);
    consented = true;
    await screen.findByText(/Connected Google as ada@example.com/, {}, { timeout: 3000 });
    await waitFor(() =>
      expect(
        document.querySelector('.pill.state[title^="Google sign-in, ada@example.com"]'),
      ).toBeTruthy(),
    );
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
  });

  it("shows code and link without an eager popup for GitHub sign-in, keeps PAT fallback, and signs out honestly", async () => {
    const open = vi.spyOn(window, "open");
    let resolvePoll: (v: {
      status: "pending" | "connected" | "failed";
      message: string | null;
    }) => void = () => {};
    const ghRow: ProviderConnection = {
      ...row("github", false),
      methods: ["github", "api_key"],
      models: [],
      tools: ["github"],
      purpose: "repositories, pull requests and issues",
    };
    let rows: ProviderConnection[] = [ghRow];
    const gitHubSignIn = vi.fn(
      () =>
        new Promise<{ status: "pending" | "connected" | "failed"; message: string | null }>(
          (resolve) => {
            resolvePoll = resolve;
          },
        ),
    );
    const disconnect = vi.fn(async () => {
      rows = [{ ...ghRow, connected: false, method: null, label: null }];
      return {
        method: "github",
        label: "octocat",
        remote_sign_out: "not_confirmed" as const,
        remote_failure: null,
      };
    });
    const client = fake(
      {
        connections: async () => rows,
        gitHubSignIn,
        disconnect,
      },
      rows,
    );
    render(<Accounts client={client} />);
    await openKey("Use a token instead");
    const pat = (await screen.findByLabelText("GitHub personal access token")) as HTMLInputElement;
    expect(pat.type).toBe("password");
    expect(pat.autocomplete).toBe("off");
    fireEvent.click(screen.getByRole("button", { name: "Continue with GitHub" }));
    expect(open).not.toHaveBeenCalled(); // user chooses browser rather than eager popup
    await screen.findByText("ABCD-1234");
    expect(screen.getByRole("button", { name: "Copy code" })).toBeTruthy();
    const link = screen.getByRole("link", { name: "Open GitHub" });
    expect(link.getAttribute("href")).toBe("https://github.com/login/device");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");

    rows = [{ ...ghRow, connected: true, method: "github", label: "octocat" }];
    resolvePoll({ status: "connected", message: "Connected GitHub as octocat." });
    await screen.findByText("Connected GitHub as octocat.", {}, { timeout: 3000 });
    await waitFor(() =>
      expect(document.querySelector('.pill.state[title^="GitHub sign-in, octocat"]')).toBeTruthy(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    const confirm = screen.getByRole("group", { name: "Sign out of GitHub?" });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(within(confirm).getByRole("button", { name: "Sign out" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      "Signed out of GitHub (octocat) on this computer, but GitHub did not confirm the sign-in ended",
    );
    expect(alert.textContent).toContain(
      "open the Authorized GitHub Apps tab in your GitHub Settings → Applications and press Revoke",
    );
    expect(alert.textContent).toContain("uninstall it under Installed GitHub Apps");
    expect(
      screen.getByRole("link", { name: "GitHub Settings → Applications" }).getAttribute("href"),
    ).toBe("https://github.com/settings/applications");
    open.mockRestore();
  });

  it("leads to choosing repositories after signing in with Enzo's GitHub App", async () => {
    const choose = "https://github.com/apps/enzo-agent/installations/new";
    const ghRow = { ...row("github", false), methods: ["github", "api_key"] };
    let rows: ProviderConnection[] = [ghRow];
    const client = fake(
      {
        connections: async () => rows,
        gitHubSignIn: vi.fn(async () => {
          rows = [{ ...ghRow, connected: true, method: "github", repositories_url: choose }];
          return {
            status: "connected" as const,
            message: "Signed in to GitHub as octocat. One step left.",
            install_url: choose,
          };
        }),
      },
      rows,
    );
    render(<Accounts client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with GitHub" }));
    await screen.findByText(/One step left/, {}, { timeout: 3000 });
    const links = screen.getAllByRole("link", { name: "Choose repositories" });
    expect(links.map((l) => l.getAttribute("href"))).toEqual([choose]); // said once
  });

  it("omits Continue with GitHub when only api_key fallback is configured and supports cancel", async () => {
    const fallbackOnly: ProviderConnection = {
      ...row("github", false),
      methods: ["api_key"],
      models: [],
      tools: ["github"],
    };
    const { rerender } = render(<Accounts client={fake({}, [fallbackOnly])} />);
    await openKey("Connect GitHub");
    await screen.findByLabelText("GitHub personal access token");
    expect(screen.queryByRole("button", { name: "Continue with GitHub" })).toBeNull();

    const oauthReady: ProviderConnection = { ...fallbackOnly, methods: ["github", "api_key"] };
    const cancelGitHubSignIn = vi.fn(async () => ({
      status: "failed" as const,
      message: "GitHub sign-in cancelled.",
    }));
    const cancellable = fake(
      {
        startGitHubSignIn: async () => ({
          login_id: "gh2",
          verification_url: "https://github.com/login/device",
          user_code: "WXYZ-5678",
          interval: 30,
          expires_in: 900,
        }),
        gitHubSignIn: async () => ({ status: "pending", message: null }),
        cancelGitHubSignIn,
      },
      [{ ...oauthReady, connected: true, method: "api_key" }],
    );
    rerender(<Accounts client={cancellable} />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with GitHub" }));
    await screen.findByText("WXYZ-5678");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await screen.findByText("GitHub sign-in cancelled.");
    expect(cancelGitHubSignIn).toHaveBeenCalledWith("gh2");
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeTruthy();
  });

  it("refreshes the connected GitHub account when sign-in completes before cancellation", async () => {
    const github = {
      ...row("github", true),
      methods: ["github", "api_key"],
      models: [],
      tools: ["github"],
    };
    let rows: ProviderConnection[] = [github];
    const onChange = vi.fn();
    const client = fake({
      connections: async () => rows,
      startGitHubSignIn: async () => ({
        login_id: "gh3",
        verification_url: "https://github.com/login/device",
        user_code: "JKLM-7890",
        interval: 30,
        expires_in: 900,
      }),
      cancelGitHubSignIn: async () => {
        rows = [{ ...github, method: "github", label: "octocat" }];
        return { status: "connected" as const, message: "Signed in to GitHub as octocat." };
      },
    });
    render(<Accounts client={client} onChange={onChange} />);

    fireEvent.click(await screen.findByRole("button", { name: "Continue with GitHub" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await screen.findByText("Signed in to GitHub as octocat.");
    await waitFor(() =>
      expect(document.querySelector('.pill.state[title^="GitHub sign-in, octocat"]')).toBeTruthy(),
    );
    expect(screen.queryByText("GitHub sign-in cancelled.")).toBeNull();
    expect(onChange).toHaveBeenCalledOnce();
  });
});
