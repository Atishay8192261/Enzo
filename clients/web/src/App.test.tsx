import { readFileSync } from "node:fs";
import type {
  AboutClient,
  AccountsClient,
  ApprovalsClient,
  ChatClient,
  ChatsClient,
  ConnectorsClient,
  ContextClient,
  FeedClient,
  FilesClient,
  GoalsClient,
  IdeasClient,
  ImagesClient,
  ImportClient,
  LibraryClient,
  LoginsClient,
  MediaClient,
  MemoryClient,
  PersonaClient,
  PlaybooksClient,
  ProjectsClient,
  QuietClient,
  RunningClient,
  SpendingClient,
  TrashClient,
} from "@enzo/chat";
import { NO_USAGE } from "@enzo/chat";
import { FakeLine } from "@enzo/chat/testing";
import {
  type AgentEvent,
  type Brain,
  type Conversation,
  type FoundFile,
  type GatewayClient,
  GatewayError,
  type GatewayEvent,
  GatewayUnreachableError,
  type Idea,
  type ImportRow,
  type PersonaEdit,
  type Playbook,
  type StoredMessage,
} from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { App, CANT_SEE, initialsOf } from "./App.tsx";
import { specOf } from "./Connectors.tsx";
import { Files } from "./Files.tsx";
import type { HomeBoardClient } from "./HomeBoard.tsx";
import type { PreviewClient } from "./PanelPreview.tsx";
import { personaOf } from "./persona.testing.ts";
import * as walk from "./places.testing.ts";
import { fakeTab, signInFake } from "./signIn.testing.ts";
import type { UpdateClient } from "./Update.tsx";
import type { VoiceClient } from "./Voice.tsx";

afterEach(() => {
  cleanup();
  localStorage.clear();
  window.history.replaceState(null, "", "/"); // each test starts at no place
});

const BRAINS: Brain[] = [
  {
    name: "claude-opus",
    provider: "anthropic",
    model: "claude-opus-5-5",
    priced: true,
    tier: "powerful",
    recommended: true,
    note: null,
    available: true,
  },
  {
    name: "grok",
    provider: "xai",
    model: "grok-4.7",
    priced: false,
    tier: "powerful",
    recommended: true,
    note: null,
    available: false,
  },
];
const CONVERSATION: Conversation = { id: "c1", kind: "main", title: null, brain: null };

/** A live event stream with nothing to say: it opens (as the SDK says) and stays open until
 * the app closes it. */
const QUIET_OFF = { start: null, end: null, days: [], feed_only: [], held: 0 };

async function* quiet(signal?: AbortSignal, opened?: () => void): AsyncGenerator<GatewayEvent> {
  opened?.();
  await new Promise<void>((resolve) => {
    if (signal?.aborted) return resolve();
    signal?.addEventListener("abort", () => resolve(), { once: true });
  });
}

async function* events(...list: AgentEvent[]): AsyncGenerator<AgentEvent> {
  for (const e of list) yield e;
}

const VOICE_OFF = {
  available: false,
  reason: "Voice notes need an OpenAI API key: connect one with /login openai.",
  account: "OpenAI",
  model: "gpt-transcribe",
  per_minute_usd: 0.0045,
};

type Client = ChatClient &
  TrashClient &
  ApprovalsClient &
  AccountsClient &
  ImagesClient &
  FilesClient &
  LibraryClient &
  GoalsClient &
  ProjectsClient &
  SpendingClient &
  ContextClient &
  QuietClient &
  LoginsClient &
  PersonaClient &
  MediaClient &
  PlaybooksClient &
  AboutClient &
  ConnectorsClient &
  ImportClient &
  MemoryClient &
  FeedClient &
  IdeasClient &
  Pick<
    ChatsClient,
    | "mainChat"
    | "forkConversation"
    | "exportConversation"
    | "conversations"
    | "searchConversations"
    | "renameConversation"
    | "deleteConversation"
    | "pinConversation"
  > &
  HomeBoardClient &
  PreviewClient &
  RunningClient &
  VoiceClient &
  UpdateClient &
  Pick<
    GatewayClient,
    | "finishSetup"
    | "pauseScheduled"
    | "resumeScheduled"
    | "webSessions"
    | "endWebSession"
    | "endOtherWebSessions"
  > &
  Partial<Pick<GatewayClient, "setup" | "name" | "image">>;

/** An idea as the gateway sends it (ADR 0059). */
const IDEA: Idea = {
  id: 1,
  text: "Learn the cello",
  why: null,
  source: "user",
  status: "open",
  created_at: new Date().toISOString(),
  closed_at: null,
  conversation_id: null,
};

const NOTHING = {
  cost_usd: 0,
  unpriced: 0,
  plan_calls: 0,
  plan_estimate_usd: 0,
  plan_unestimated: 0,
  calls: 0,
  input_tokens: 0,
  output_tokens: 0,
  cached_input_tokens: 0,
};

const NO_SPENDING = {
  zone: "UTC",
  days: 30,
  today: NOTHING,
  week: NOTHING,
  total: NOTHING,
  by_enzo: NOTHING,
  per_day: [],
  per_model: [],
  top_chats: [],
};

const MEDIA = {
  spent_today_usd: 0,
  limit_usd: 2,
  limit_chosen: false,
  made_today: 0,
  unknown_costs_today: 0,
  makers: [],
  recent: [],
};

function fakeClient(overrides: Partial<Client> = {}): Client {
  return {
    projects: vi.fn(async () => []),
    grantProject: vi.fn(),
    revokeProject: vi.fn(),
    media: vi.fn(async () => MEDIA),
    spending: vi.fn(async () => NO_SPENDING),
    context: vi.fn(async () => null),
    quiet: vi.fn(async () => QUIET_OFF),
    setQuiet: vi.fn(async (start: string, end: string) => ({ ...QUIET_OFF, start, end })),
    setQuietDays: vi.fn(async (days: string[]) => ({ ...QUIET_OFF, days })),
    setQuietFeedOnly: vi.fn(async (kinds: string[]) => ({ ...QUIET_OFF, feed_only: kinds })),
    quietOff: vi.fn(async () => QUIET_OFF),
    phone: vi.fn(async () => ({
      on: false,
      server: "https://ntfy.sh",
      topic: null,
      subscribe: null,
    })),
    phoneOn: vi.fn(async () => ({
      on: false,
      server: "https://ntfy.sh",
      topic: null,
      subscribe: null,
    })),
    phoneOff: vi.fn(async () => ({
      on: false,
      server: "https://ntfy.sh",
      topic: null,
      subscribe: null,
    })),
    phoneTest: vi.fn(async () => false),
    logins: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginsSetup: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginsUnlock: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginsLock: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginDelete: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginAdd: vi.fn(async () => ({ id: "x", site: "", username: "" })),
    setMediaLimit: vi.fn(async () => MEDIA),
    playbooks: vi.fn(async () => ({ folder: "~/.config/enzo/skills", playbooks: [] })),
    about: vi.fn(async () => ({
      text: "",
      seen: null,
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    })),
    saveAbout: vi.fn(async (text: string) => ({
      text,
      seen: "h1",
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    })),
    openAbout: vi.fn(async () => ({ location: "~/.config/enzo/about.md", opened: false })),
    persona: vi.fn(async () => personaOf()),
    choosePersona: vi.fn(async (edit: PersonaEdit) =>
      personaOf(edit.name?.trim() || "Enzo", edit.preset ?? "friend"),
    ),
    savePersonaWords: vi.fn(async (text: string) => personaOf("Enzo", "friend", text)),
    openPersona: vi.fn(async () => ({ location: "~/.config/enzo/persona.md", opened: false })),
    finishSetup: vi.fn(async () => ({ done: true, finished_at: null, mac: false })),
    connectors: vi.fn(async () => []),
    checkConnector: vi.fn(),
    addConnector: vi.fn(),
    recheckConnector: vi.fn(),
    removeConnector: vi.fn(async () => {}),
    startConnectorSignIn: vi.fn(),
    signInAgainConnector: vi.fn(),
    connectorSignIn: vi.fn(),
    cancelConnectorSignIn: vi.fn(async () => ({
      status: "failed" as const,
      message: null,
      preview: null,
    })),
    importPrompt: vi.fn(async () => "List everything you remember about me"),
    sensitiveTopics: vi.fn(async () => ({ on: false, words: "" })),
    setSensitiveTopics: vi.fn(async (on: boolean) => ({ on, words: "" })),
    memories: vi.fn(async () => ({ memories: [], file: null })),
    forgetMemory: vi.fn(),
    setMemoryQuiet: vi.fn(),
    setMemoryAlways: vi.fn(),
    readImport: vi.fn(async () => []),
    saveImport: vi.fn(async () => ({ memories: 0, people: 0, skipped: [] })),
    playbook: vi.fn(),
    savePlaybook: vi.fn(),
    openPlaybook: vi.fn(),
    deletePlaybook: vi.fn(),
    uploadImage: vi.fn(async (_data: unknown, options?: { name?: string }) => ({
      id: "img_0123456789abcdef",
      media_type: "image/png",
      width: 1456,
      height: 819,
      bytes: 1000,
      name: options?.name ?? null,
      stripped: [],
    })),
    connections: async () => [],
    connect: vi.fn(async () => ({ replaced: null })),
    disconnect: vi.fn(async () => ({
      method: "api_key",
      label: null,
      remote_sign_out: null,
      remote_failure: null,
    })),
    checkConnection: async () => ({ ok: true, detail: null }),
    startChatGPTSignIn: async () => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/chatgpt/l1",
    }),
    chatGPTSignIn: async () => ({
      status: "pending" as const,
      message: null,
      first_time: false,
      usage_url: "https://chatgpt.com/settings/usage",
    }),
    startGoogleSignIn: async () => ({
      login_id: "g1",
      url: "http://127.0.0.1:8787/auth/google/g1",
      needs_client: false,
      message: null,
    }),
    googleSignIn: async () => ({ status: "pending" as const, message: null }),
    setGoogleClient: vi.fn(async () => {}),
    forgetGoogleClient: vi.fn(async () => {}),
    startTavilySignIn: async () => ({
      login_id: "t1",
      url: "http://127.0.0.1:8787/auth/tavily/t1",
    }),
    tavilySignIn: async () => ({ status: "pending" as const, message: null }),
    startGitHubSignIn: async () => ({
      login_id: "gh1",
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 5,
      expires_in: 900,
    }),
    gitHubSignIn: async () => ({ status: "pending" as const, message: null }),
    cancelGitHubSignIn: vi.fn(async () => ({ status: "failed" as const, message: null })),
    cancelChatGPTSignIn: vi.fn(),
    cancelGoogleSignIn: vi.fn(),
    cancelTavilySignIn: vi.fn(),
    health: async () => ({ status: "ok", version: "1", env: "test" }),
    brains: async () => BRAINS,
    createConversation: async () => CONVERSATION,
    keepConversation: vi.fn(async () => {}),
    conversation: async () => CONVERSATION,
    messages: async (): Promise<StoredMessage[]> => [],
    chooseBrain: vi.fn(async () => {}),
    send: () => events(),
    resume: () => events(),
    decide: vi.fn(async () => {}),
    sessionApprovals: vi.fn(async () => []),
    revokeSessionApproval: vi.fn(async () => {}),
    stop: vi.fn(async () => false),
    queue: vi.fn(async () => {}),
    takeBack: vi.fn(async () => null),
    reorderWaiting: vi.fn(async () => {}),
    live: () => events(),
    usage: async () => ({ total: NO_USAGE, turns: [] }),
    conversationScheduled: async () => [],
    file: vi.fn(async () => new Blob(["# Plan"])),
    library: vi.fn(async () => ({ items: [], folder: "~/Enzo", by_meaning: true })),
    keepInLibrary: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    libraryText: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    removeFromLibrary: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    uploadDocument: vi.fn(async (_data: unknown, options: { name: string }) => ({
      path: `Documents/${options.name}`,
      name: options.name,
      location: `~/Enzo/Documents/${options.name}`,
      bytes: 4,
      media_type: "application/pdf",
    })),
    goals: vi.fn(async () => ({ goals: [], file: null })),
    home: vi.fn(async () => walk.EMPTY_HOME),
    dismissHappened: vi.fn(async () => {}),
    dismissConnect: vi.fn(async () => {}),
    cancelWatch: vi.fn(async () => {}),
    hidePanel: vi.fn(async () => {}),
    shareLocation: vi.fn(async () => {}),
    forgetLocation: vi.fn(async () => {}),
    showPanel: vi.fn(async () => {}),
    addPanel: vi.fn(),
    refreshPanel: vi.fn(),
    saveHomeLayout: vi.fn(async () => {}),
    deletePanel: vi.fn(async () => {}),
    feed: vi.fn(async () => ({ items: [], unread: 0, seen_at: null })),
    feedSeen: vi.fn(async () => ({ items: [], unread: 0, seen_at: null })),
    ideas: vi.fn(async () => []),
    addIdea: vi.fn(async (text: string) => ({ ...IDEA, text })),
    closeIdea: vi.fn(async (id: number, status: "started" | "dismissed") => ({
      ...IDEA,
      id,
      status,
    })),
    mainChat: vi.fn(async () => "main-chat"),
    forkConversation: vi.fn(async () => ({ id: "forked", title: "Trip (fork)" })),
    exportConversation: vi.fn(async () => ({
      path: "Exports/Trip 2026-12-07.md",
      name: "Trip 2026-12-07.md",
      location: "~/Enzo/Exports/Trip 2026-12-07.md",
      bytes: 2048,
      media_type: "text/markdown",
    })),
    conversations: vi.fn(async () => []),
    searchConversations: vi.fn(async () => ({ results: [], by_meaning: true })),
    findFiles: vi.fn(async (): Promise<FoundFile[]> => []),
    renameConversation: vi.fn(async () => {}),
    deleteConversation: vi.fn(async () => {}),
    trashedConversations: vi.fn(async () => []),
    restoreConversation: vi.fn(async () => {}),
    deleteForever: vi.fn(async () => 1),
    emptyTrash: vi.fn(async () => 0),
    pinConversation: vi.fn(async () => {}),
    scheduled: vi.fn(async () => []),
    cancelScheduled: vi.fn(async () => {}),
    pauseScheduled: vi.fn(),
    resumeScheduled: vi.fn(),
    webSessions: vi.fn(async () => []),
    endWebSession: vi.fn(),
    endOtherWebSessions: vi.fn(async () => 0),
    helpers: vi.fn(async () => []),
    stopHelper: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    workflowRuns: vi.fn(async () => []),
    stopWorkflowRun: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    update: vi.fn(async () => ({
      current: "1",
      latest: "1",
      available: false,
      can_update: false,
      how: null,
      notes: "https://github.com/Atishay8192261/Enzo/releases",
    })),
    applyUpdate: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    events: quiet,
    voice: vi.fn(async () => VOICE_OFF),
    transcribe: vi.fn(async () => {
      throw new Error("not in this test");
    }),
    ...overrides,
  };
}

describe("App", () => {
  it("creates exactly one conversation even when React runs effects twice (StrictMode)", async () => {
    const createConversation = vi.fn(async () => CONVERSATION);
    render(
      <StrictMode>
        <App client={fakeClient({ createConversation })} />
      </StrictMode>,
    );
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    expect(createConversation).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem("enzo.conversation")).toBe("c1");
  });

  it("keeps the message box hint to one line on a phone", async () => {
    const hint = async () => {
      localStorage.setItem("enzo.conversation", "c1");
      render(
        <App
          client={fakeClient({
            messages: async () => [{ role: "user", parts: [{ type: "text", text: "hi" }] }],
          })}
        />,
      );
      await screen.findByText("hi");
      const box = screen.getByRole("textbox", { name: "Message" });
      const said = box.getAttribute("placeholder");
      cleanup();
      return said;
    };
    expect(await hint()).toBe("Message Enzo"); // jsdom has no matchMedia: a narrow window
    const roomy = (media: string) => media === "(min-width: 600px)";
    vi.stubGlobal(
      "matchMedia",
      vi.fn((media: string) => ({
        matches: roomy(media),
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    expect(await hint()).toBe("Message Enzo, / for playbooks, @ for files");
  });

  it.each([true, false])("keeps the reader’s place during a reply (wide: %s)", async (wide) => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((media: string) => ({
        matches: wide && media === "(min-width: 1024px)",
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    let finish!: () => void;
    const next = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const send = async function* (): AsyncGenerator<AgentEvent> {
      yield { type: "text", text: "Half the reply." };
      await next;
      yield { type: "text", text: " The next part." };
    };
    const phoneScroll = document.createElement("div");
    const originalScroller = Object.getOwnPropertyDescriptor(document, "scrollingElement");
    if (!wide) {
      Object.defineProperty(document, "scrollingElement", {
        value: phoneScroll,
        configurable: true,
      });
      onTestFinished(() => {
        if (originalScroller) Object.defineProperty(document, "scrollingElement", originalScroller);
        else Reflect.deleteProperty(document, "scrollingElement");
      });
    }
    render(<App client={fakeClient({ send })} />);
    const box = await screen.findByRole("textbox", { name: "Message" });
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    const main = screen.getByRole("main");
    const stage = wide ? main.parentElement : phoneScroll;
    const end = main.querySelector(".end");
    if (!stage || !end) throw new Error("Missing conversation scroll containers");
    const scroll = vi.fn();
    Object.defineProperty(end, "scrollIntoView", { value: scroll });
    Object.defineProperties(stage, {
      scrollHeight: { value: 1600 },
      clientHeight: { value: 500 },
      scrollTop: { value: 100, writable: true },
    });
    fireEvent.change(box, { target: { value: "Tell me more" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await screen.findByText("Half the reply.");
    expect(scroll).toHaveBeenCalled();
    scroll.mockClear();
    fireEvent.scroll(wide ? stage : window);
    const latest = screen.getByRole("button", { name: "Jump to the end" });
    await act(async () => finish());
    expect(scroll).not.toHaveBeenCalled();
    fireEvent.click(latest);
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(box);
    expect(screen.queryByRole("button", { name: "Jump to the end" })).toBeNull();
  });

  it("opens Home as the whole window on a wide screen, and Chat brings the column back", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((media: string) => ({
        matches: media === "(min-width: 1024px)",
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
      window.location.hash = "";
    });
    const { container } = render(<App client={fakeClient()} />);
    await screen.findByRole("textbox", { name: "Message" });
    const column = screen.getByRole("complementary", { name: "Home" });
    expect(column.tagName).toBe("ASIDE");
    fireEvent.click(screen.getByRole("button", { name: "Show Home full window" }));
    await waitFor(() => expect(window.location.hash).toBe("#home"));
    const page = await screen.findByRole("region", { name: "Home" });
    expect(page.closest(".thread")).not.toBeNull();
    expect(screen.queryByRole("complementary", { name: "Home" })).toBeNull();
    expect(container.firstElementChild?.classList.contains("home-full")).toBe(true);
    // The places become Home, Chat and Projects, with Home current, and the message box stays.
    const places = screen.getByRole("navigation", { name: "Places" });
    expect(within(places).getByRole("button", { name: "Home" }).getAttribute("aria-current")).toBe(
      "page",
    );
    expect(screen.getByRole("textbox", { name: "Message" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Show Home full window" })).toBeNull();
    fireEvent.click(within(places).getByRole("button", { name: "Chat" }));
    await screen.findByRole("complementary", { name: "Home" });
    expect(screen.queryByRole("region", { name: "Home" })).toBeNull();
    expect(screen.getByRole("main")).toBeTruthy();
  });

  it("connects, lists brains and streams a reply", async () => {
    const client = fakeClient({
      send: () =>
        events(
          { type: "text", text: "Paris" },
          {
            type: "done",
            stop: "final_answer",
            text: "Paris",
            steps: 1,
            cost_usd: 0.0021,
            brain: "claude-opus",
            model: "claude-opus-5-5",
            failure: null,
            plan: false,
            usage: NO_USAGE,
          },
        ),
    });
    render(<App client={client} />);
    const input = await screen.findByLabelText("Message");
    await walk.openMenu();
    // grouped by tier; a model without a connected account is listed but cannot be picked
    const grok = screen.getByRole<HTMLOptionElement>("option", {
      name: "★ grok · grok-4.7 · cost unknown · connect xai",
    });
    expect(grok.disabled).toBe(true);
    expect(grok.parentElement?.getAttribute("label")).toBe("powerful: hardest tasks");
    expect(screen.getByRole<HTMLOptionElement>("option", { name: "Any fast model" }).disabled).toBe(
      true,
    );
    fireEvent.change(input, { target: { value: "Capital of France?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Paris")).toBeDefined();
    expect(screen.getByText("Capital of France?")).toBeDefined();
    expect(screen.getByText("cost $0.0021")).toBeDefined();
    expect(screen.getByText("claude-opus")).toBeDefined(); // which model wrote the reply
  });

  it("shows how full the chat is, and turns to the warning look near a summary (EZ-12)", async () => {
    const use = {
      brain: "claude-opus",
      tokens: 1_000,
      percent: 12,
      compact_at: 8_000,
      limit: 9_000,
      instructions: 600,
      recalled: 40,
      chat: 360,
      summary: 0,
    };
    const client = fakeClient({
      send: () =>
        events({
          type: "done",
          stop: "final_answer",
          text: "Paris",
          steps: 1,
          cost_usd: null,
          brain: "claude-opus",
          model: "claude-opus-5-5",
          failure: null,
          plan: false,
          usage: NO_USAGE,
          context: { ...use, tokens: 6_800, chat: 6_160, percent: 85 },
        }),
      context: vi.fn(async () => use),
    });
    localStorage.setItem("enzo.conversation", "c1");
    render(<App client={client} />);
    await walk.openMenu();
    const meter = await screen.findByRole("meter", { name: "Context" });
    const box = meter.parentElement as HTMLElement;
    expect(meter.getAttribute("value")).toBe("12");
    expect(box.className).not.toContain("near");
    expect(box.getAttribute("title")).toContain("Memory and notes: 40");
    const input = await screen.findByLabelText("Message");
    fireEvent.change(input, { target: { value: "Capital of France?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(meter.getAttribute("value")).toBe("85"));
    expect(box.className).toContain("near");
    expect(box.textContent).toBe("85%");
  });

  it("attaches a file the reply made, ready to save (ADR 0038)", async () => {
    const plan = {
      path: "notes/plan.md",
      name: "plan.md",
      location: "~/Enzo/notes/plan.md",
      bytes: 4200,
      media_type: "text/markdown",
    };
    const file = vi.fn(async () => new Blob(["# Plan"]));
    const client = fakeClient({
      file,
      send: () =>
        events({
          type: "done",
          stop: "final_answer",
          text: "Your plan is ready.",
          steps: 2,
          cost_usd: null,
          brain: null,
          model: null,
          failure: null,
          plan: false,
          usage: NO_USAGE,
          files: [plan],
        }),
    });
    const made = vi.fn(() => "blob:plan");
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() }));
    render(<App client={client} />);
    const input = await screen.findByLabelText("Message");
    fireEvent.change(input, { target: { value: "write my plan" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const save = await screen.findByRole("button", { name: "Save plan.md" });
    // In the reply that says it is ready, with its size and where it is.
    const reply = screen.getByText("Your plan is ready.").closest("li");
    expect(reply?.contains(save)).toBe(true);
    expect(save.textContent).toContain("4.2 KB · ~/Enzo/notes/plan.md");
    fireEvent.click(save);
    await waitFor(() => expect(clicked).toHaveBeenCalledTimes(1));
    expect(file).toHaveBeenCalledWith("notes/plan.md");
    clicked.mockRestore();
    vi.unstubAllGlobals();
  });

  it("shows a picture Enzo made in the reply, fetched with the token (ADR 0045)", async () => {
    const file = vi.fn(async () => new Blob(["png"], { type: "image/png" }));
    const client = fakeClient({
      file,
      messages: async (): Promise<StoredMessage[]> => [
        { role: "user", parts: [{ type: "text", text: "draw a fox" }] },
        {
          role: "assistant",
          parts: [{ type: "text", text: "Here it is." }],
          files: [
            {
              path: "Images/fox.png",
              name: "fox.png",
              location: "~/Enzo/Images/fox.png",
              bytes: 2048,
              media_type: "image/png",
            },
            {
              path: "notes/a.md",
              name: "a.md",
              location: "~/Enzo/notes/a.md",
              bytes: 10,
              media_type: "text/markdown",
            },
          ],
        },
      ],
    });
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:fox", revokeObjectURL: vi.fn() }),
    );
    localStorage.setItem("enzo.conversation", "c1");
    render(<App client={client} />);
    const picture = await screen.findByRole("img", { name: "fox.png" });
    expect(picture.getAttribute("src")).toBe("blob:fox");
    expect(file).toHaveBeenCalledWith("Images/fox.png");
    expect(file).not.toHaveBeenCalledWith("notes/a.md"); // only pictures and videos are shown
    expect(screen.getByRole("button", { name: "Save fox.png" })).toBeTruthy();
    vi.unstubAllGlobals();
  });

  it("after an update's reload, opens this tab's chat with its unsent words (ADR 0054)", async () => {
    const conversation = vi.fn(async (id: string) => ({ ...CONVERSATION, id }));
    localStorage.setItem("enzo.conversation", "other-tab");
    sessionStorage.setItem(
      "enzo.update.handoff",
      JSON.stringify({ chat: "mine", text: "half a thought" }),
    );
    render(<App client={fakeClient({ conversation })} />);
    const box = (await screen.findByRole("textbox", { name: "Message" })) as HTMLTextAreaElement;
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("mine"));
    expect(conversation).not.toHaveBeenCalledWith("other-tab");
    await waitFor(() => expect(box.value).toBe("half a thought"));
    expect(sessionStorage.getItem("enzo.update.handoff")).toBeNull(); // once
  });

  const madePlan = (file: () => Promise<Blob>) =>
    fakeClient({
      file: vi.fn(file),
      messages: async (): Promise<StoredMessage[]> => [
        { role: "user", parts: [{ type: "text", text: "write my plan" }] },
        {
          role: "assistant",
          parts: [{ type: "text", text: "Ready." }],
          files: [
            {
              path: "notes/plan.md",
              name: "plan.md",
              location: "~/Enzo/notes/plan.md",
              bytes: 10,
              media_type: "text/markdown",
            },
          ],
        },
      ],
    });

  it("says plainly when a file could not be saved", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    render(
      <App
        client={madePlan(async () => {
          throw new GatewayError("/files/notes/plan.md failed: HTTP 500: disk error", 500);
        })}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Save plan.md" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't save plan.md");
    expect(screen.getByRole("button", { name: "Save plan.md" })).toBeTruthy(); // try again
  });

  it("marks a file that is gone from the Enzo folder, says so, and saves it once it is back", async () => {
    // Deleted later in the chat, or by the user (a reopened chat no longer lists it); an undo
    // can bring it back, so the button stays.
    localStorage.setItem("enzo.conversation", "c1");
    let there = false;
    render(
      <App
        client={madePlan(async () => {
          if (there) return new Blob(["plan"]);
          throw new GatewayError(
            "/files/notes/plan.md failed: HTTP 404: notes/plan.md is not a file in your Enzo folder",
            404,
          );
        })}
      />,
    );
    URL.createObjectURL = vi.fn(() => "blob:plan");
    URL.revokeObjectURL = vi.fn();
    const button = await screen.findByRole("button", { name: "Save plan.md" });
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "plan.md is no longer in your Enzo folder: it was moved or deleted.",
    );
    expect(button.className).toContain("gone");
    expect(button.textContent).toContain("No longer in your Enzo folder");

    there = true; // undone
    fireEvent.click(button);
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(button.className).not.toContain("gone");
    expect(button.textContent).toContain("~/Enzo/notes/plan.md");
  });

  it("shows a file made again at the same path as new, not as gone", async () => {
    const plan = {
      path: "notes/plan.md",
      name: "plan.md",
      location: "~/Enzo/notes/plan.md",
      bytes: 10,
      media_type: "text/markdown",
    };
    const client = madePlan(async () => {
      throw new GatewayError("/files/notes/plan.md failed: HTTP 404: gone", 404);
    });
    const { rerender } = render(<Files files={[plan]} client={client} />);
    fireEvent.click(screen.getByRole("button", { name: "Save plan.md" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Save plan.md" }).className).toContain("gone"),
    );
    rerender(<Files files={[{ ...plan, bytes: 12 }]} client={client} />); // a later reply's
    expect(screen.getByRole("button", { name: "Save plan.md" }).className).not.toContain("gone");
  });

  it("shows the exact action for approval and resumes after a yes", async () => {
    const decide = vi.fn(async () => {});
    const client = fakeClient({
      decide,
      send: () =>
        events(
          {
            type: "approval_needed",
            id: "appr_1",
            tool: "send_email",
            summary: "Email bob@example.com",
            detail: "To: bob@example.com\nhi",
            arguments: { to: "bob@example.com", body: "hi" },
            privacy: ["This includes a health detail: “my wife is pregnant”"],
          },
          {
            type: "done",
            stop: "approval_pending",
            text: "Waiting",
            steps: 1,
            cost_usd: null,
            brain: null,
            model: null,
            failure: null,
            plan: false,
            usage: NO_USAGE,
          },
        ),
      resume: () =>
        events({
          type: "done",
          stop: "final_answer",
          text: "Sent.",
          steps: 2,
          cost_usd: null,
          brain: null,
          model: null,
          failure: null,
          plan: false,
          usage: NO_USAGE,
        }),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "email bob" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const card = await screen.findByRole("region", { name: "Approval needed" });
    expect(card.textContent).toContain("Email bob@example.com"); // plain words (§10.3)
    expect(card.textContent).not.toContain("send_email");
    expect(card.textContent).toContain("What it changes"); // the detail, e.g. a merge's diff
    expect(card.textContent).toContain("To: bob@example.com");
    expect(card.textContent).toContain('"to": "bob@example.com"'); // the exact action (§12.3)
    // What private detail it sends, said plainly (ADR 0029).
    const details = within(card).getByRole("list", { name: "Private details" });
    expect(details.textContent).toBe("This includes a health detail: “my wife is pregnant”");
    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    expect(await screen.findByText("Sent.")).toBeDefined();
    expect(decide).toHaveBeenCalledWith("c1", "appr_1", true, false);
    expect(screen.queryByRole("region", { name: "Approval needed" })).toBeNull();
  });

  const CARD = {
    id: "appr_1",
    tool: "create_file",
    summary: "Create notes.md",
    detail: null,
    arguments: { path: "notes.md" },
  };

  /** A chat waiting on one card (`appr_1`), as a reopened app shows it. */
  function waitingOn(overrides: Partial<Client>): Client {
    const client = fakeClient({
      conversation: async () => ({ ...CONVERSATION, pending_approvals: [CARD] }),
      ...overrides,
    });
    // A first visit makes the chat: the app opens it as the gateway has it.
    return { ...client, createConversation: () => client.conversation("c1") };
  }

  it("shows the browser and Take control in a reopened chat whose card needs them", async () => {
    URL.createObjectURL = vi.fn(() => "blob:page");
    URL.revokeObjectURL = vi.fn();
    const client = waitingOn({
      conversation: async () => ({
        ...CONVERSATION,
        pending_approvals: [{ ...CARD, tool: "browser_ask_control", summary: "Take control" }],
        browser: "shop.test",
      }),
      browserPreview: async () => new Blob(["x"], { type: "image/png" }),
      takeBrowserControl: vi.fn(),
    } as Partial<Client>);
    render(<App client={client} />);
    expect(await screen.findByRole("button", { name: "Take control" })).toBeTruthy();
  });

  it("sends a card's answer once: its buttons wait while it is on its way (#139)", async () => {
    let answer = () => {};
    const decide = vi.fn(() => new Promise<void>((resolve) => (answer = resolve)));
    const resume = vi.fn(() => events());
    render(<App client={waitingOn({ decide, resume })} />);
    const yes = await screen.findByRole("button", { name: "Allow" });
    fireEvent.click(yes);
    fireEvent.click(yes);
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    const card = screen.getByRole("region", { name: "Approval needed" });
    for (const b of within(card).getAllByRole("button")) {
      expect((b as HTMLButtonElement).disabled).toBe(true);
    }
    await act(async () => answer());
    await waitFor(() => expect(resume).toHaveBeenCalledTimes(1));
    expect(decide).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a card already answered elsewhere shows the saved outcome, not an error (#139)", async () => {
    let answered = false;
    const decide = vi.fn(async () => {
      answered = true; // another window answered first
      throw new GatewayError("approval appr_1 was already decided", 409);
    });
    const resume = vi.fn(() => events());
    const client = waitingOn({
      decide,
      resume,
      conversation: async () => ({
        ...CONVERSATION,
        pending_approvals: answered ? [] : [CARD],
      }),
      messages: async (): Promise<StoredMessage[]> =>
        answered ? [{ role: "assistant", parts: [{ type: "text", text: "Made notes.md." }] }] : [],
    });
    render(<App client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow" }));
    expect(await screen.findByText("Made notes.md.")).toBeDefined();
    expect(screen.queryByRole("region", { name: "Approval needed" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(resume).not.toHaveBeenCalled(); // the window that answered runs it, once
  });

  it("follows a card answered elsewhere until that window's turn ends, never resuming it (#139)", async () => {
    const line = new FakeLine();
    const decide = vi.fn(async () => {
      throw new GatewayError("approval appr_1 was already decided", 409);
    });
    const resume = vi.fn(() => events());
    const next = { ...CARD, id: "appr_2", summary: "Create more.md" };
    let cards = [CARD];
    const theirs = line.client();
    const client = waitingOn({
      ...theirs,
      events: (signal?: AbortSignal, opened?: () => void) => line.events(signal, opened),
      decide,
      resume,
      conversation: async (id: string) => ({
        ...(await theirs.conversation(id)),
        pending_approvals: decide.mock.calls.length ? cards : [CARD],
      }),
    });
    render(<App client={client} />);
    await screen.findByRole("button", { name: "Allow" });
    cards = [];
    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Allow" })).toBeNull());
    // The other window's step starts a moment later, and this one follows it.
    act(() => line.other("m1", "go on"));
    act(() => line.say("Making"));
    expect(await screen.findByText("Making")).toBeDefined();
    cards = [next];
    act(() => line.turn?.put({ type: "approval_needed", privacy: [], ...next }));
    act(() => line.finish("Made notes.md."));
    expect(await screen.findByText("Made notes.md.")).toBeDefined();
    const card = await screen.findByRole("region", { name: "Approval needed" });
    expect(card.textContent).toContain("Create more.md"); // the card that turn paused on
    expect(screen.queryByRole("alert")).toBeNull();
    expect(resume).not.toHaveBeenCalled();
  });

  it("a card answered in another window goes here too, with nothing pressed (ADR 0117)", async () => {
    const line = new FakeLine();
    const theirs = line.client();
    let cards = [CARD];
    const client = waitingOn({
      ...theirs,
      events: (signal?: AbortSignal, opened?: () => void) => line.events(signal, opened),
      conversation: async (id: string) => ({
        ...(await theirs.conversation(id)),
        pending_approvals: cards,
      }),
    });
    render(<App client={client} />);
    await screen.findByRole("button", { name: "Allow" });
    cards = [];
    act(() => line.other("m1", "yes"));
    act(() => line.finish("Made it."));
    expect(await screen.findByText("Made it.")).toBeDefined();
    expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
  });

  it("a refusal for a card still waiting is shown (#139)", async () => {
    const decide = vi.fn(async () => {
      throw new GatewayError("this action asks every time", 409);
    });
    render(<App client={waitingOn({ decide })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow" }));
    expect((await screen.findByRole("alert")).textContent).toContain("asks every time");
    const card = screen.getByRole("region", { name: "Approval needed" });
    expect((within(card).getByRole("button", { name: "Deny" }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });

  it("shows a code change's diff as a readable diff, added and removed lines marked", async () => {
    const diff =
      "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2";
    const client = fakeClient({
      send: () =>
        events({
          type: "approval_needed",
          id: "appr_2",
          tool: "edit_code",
          summary: "Change app.py in app",
          detail: diff,
          arguments: { project: "app", path: "app.py" },
          privacy: [],
        }),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "fix it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const card = await screen.findByRole("region", { name: "Approval needed" });
    const shown = within(card).getByLabelText("Changes");
    const line = (kind: string) =>
      [...shown.querySelectorAll(`.diff-line.${kind}`)].map((l) => l.textContent);
    expect(line("added")).toEqual(["Added: +    return 2\n"]);
    expect(line("removed")).toEqual(["Removed: -    return 1\n"]);
    expect(line("hunk")).toEqual(["@@ -1,2 +1,2 @@\n"]);
    expect(line("context")).toEqual([" def f():\n"]);
  });

  it("says when Enzo is using the browser, with a way to stop it (ADR 0027)", async () => {
    const stop = vi.fn(async () => true);
    const waiting: AgentEvent = {
      type: "done",
      stop: "approval_pending",
      text: "Waiting",
      steps: 1,
      cost_usd: null,
      brain: null,
      model: null,
      failure: null,
      plan: false,
      usage: NO_USAGE,
    };
    const client = fakeClient({
      stop,
      send: () => events({ type: "browser", site: "shop.example" }, waiting),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "buy it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const sign = await screen.findByRole("status");
    expect(sign.textContent).toContain("Enzo is using your browser: shop.example");
    // With the composer, which stays on screen: a long chat scrolled up still shows how to stop.
    expect(sign.closest(".dock")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(screen.queryByText(/Enzo is using your browser/)).toBeNull());
    expect(stop).toHaveBeenCalledWith("c1", {});
  });

  it("says when Enzo is using the computer, with a way to stop it (ADR 0035)", async () => {
    const stop = vi.fn(async () => true);
    const waiting: AgentEvent = {
      type: "done",
      stop: "approval_pending",
      text: "Waiting",
      steps: 1,
      cost_usd: null,
      brain: null,
      model: null,
      failure: null,
      plan: false,
      usage: NO_USAGE,
    };
    const client = fakeClient({
      stop,
      send: () => events({ type: "computer", app: "Postbox" }, waiting),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "send it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const sign = await screen.findByRole("status");
    expect(sign.textContent).toContain("Enzo is using your computer: Postbox");
    expect(sign.closest(".dock")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(screen.queryByText(/Enzo is using your computer/)).toBeNull());
    expect(stop).toHaveBeenCalledWith("c1", {});
  });

  it("restores the conversation history", async () => {
    const client = fakeClient({
      messages: async () => [
        {
          role: "user",
          parts: [
            { type: "text", text: "earlier question" },
            { type: "text", text: "[ctx]" },
          ],
        },
        {
          role: "assistant",
          parts: [{ type: "text", text: "**earlier** answer, see [BBC](https://www.bbc.com)" }],
        },
      ],
    });
    render(<App client={client} />);
    // Replies are formatted, not raw Markdown (#37).
    expect((await screen.findByText("earlier")).tagName).toBe("STRONG");
    expect(screen.getByRole("link", { name: "BBC" }).getAttribute("target")).toBe("_blank");
    expect(screen.queryByText(/\*\*/)).toBeNull();
    expect(screen.queryByText("[ctx]")).toBeNull();
  });

  it("names the model under each reply of a reopened chat, as the terminal does", async () => {
    const client = fakeClient({
      messages: async () => [
        { role: "user", parts: [{ type: "text", text: "first question" }] },
        { role: "assistant", parts: [{ type: "text", text: "first answer" }] },
        { role: "user", parts: [{ type: "text", text: "second question" }] },
        { role: "assistant", parts: [{ type: "text", text: "second answer" }] },
      ],
      usage: async () => ({
        total: NO_USAGE,
        turns: [
          { ...NO_USAGE, models: ["gpt-6.2-sol"] },
          // A fallback answered the second: the model that gave the reply is named.
          { ...NO_USAGE, models: ["gpt-6.2-sol", "claude-sonnet-5-5"] },
        ],
      }),
    });
    render(<App client={client} />);
    const reply = async (text: string) =>
      (await screen.findByText(text)).closest("li")?.querySelector(".by")?.textContent;
    expect(await reply("first answer")).toBe("gpt-6.2-sol");
    expect(await reply("second answer")).toBe("claude-sonnet-5-5");
  });

  it("shows the glass mark as the tab's icon, and none beside a reply", async () => {
    const client = fakeClient({
      messages: async () => [
        { role: "user", parts: [{ type: "text", text: "hi" }] },
        { role: "assistant", parts: [{ type: "text", text: "hello" }] },
      ],
    });
    const { container } = render(<App client={client} />);
    await screen.findByText("hello");
    const marks = (selector: string) =>
      [...container.querySelectorAll<HTMLImageElement>(selector)].map((i) => i.getAttribute("src"));
    expect(marks("li.assistant img.avatar")).toEqual([]); // the new look: bubbles, no avatar
    expect(container.querySelector(".face")).toBeNull();
    const page = readFileSync(`${process.cwd()}/index.html`, "utf8");
    expect(page).toContain('<link rel="icon" type="image/svg+xml" href="/enzo.svg" />');
    const svg = new DOMParser().parseFromString(
      readFileSync(`${process.cwd()}/public/enzo.svg`, "utf8"),
      "image/svg+xml",
    );
    expect(svg.querySelector("parsererror")).toBeNull();
    expect(svg.documentElement.getAttribute("viewBox")).toBe("0 0 100 100");
  });

  it("stores the model or tier the user picks", async () => {
    const chooseBrain = vi.fn(async () => {});
    render(<App client={fakeClient({ chooseBrain })} />);
    await screen.findByLabelText("Message");
    await walk.openMenu();
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "claude-opus" } });
    await waitFor(() => expect(chooseBrain).toHaveBeenCalledWith("c1", "claude-opus"));
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "powerful" } });
    await waitFor(() => expect(chooseBrain).toHaveBeenCalledWith("c1", "powerful"));
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "" } });
    await waitFor(() => expect(chooseBrain).toHaveBeenLastCalledWith("c1", null));
  });

  it("reloads the models after an account is connected", async () => {
    const brains = vi.fn(async () => BRAINS);
    const connections = async () => [
      {
        provider: "xai",
        connected: false,
        method: null,
        connected_at: null,
        methods: ["api_key"],
        models: ["grok-4.7"],
        tools: [],
        purpose: null,
        label: null,
      },
    ];
    render(<App client={fakeClient({ brains, connections })} />);
    await walk.openSettings("Accounts");
    fireEvent.click(await screen.findByRole("button", { name: "Connect xAI" }));
    fireEvent.change(await screen.findByLabelText("xai API key"), {
      target: { value: "fake-xai-000000000000" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    await screen.findByText("Connected xAI.");
    await waitFor(() => expect(brains).toHaveBeenCalledTimes(2)); // startup + after connecting
  });

  it("groups a long run of successful tool steps and leaves failures visible", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "Check the plan" }] },
      {
        role: "assistant",
        parts: [
          { type: "tool_call", id: "failed", label: "Opening unavailable plan" },
          ...[1, 2, 3, 4].map((n) => ({
            type: "tool_call",
            id: `step-${n}`,
            label: `Reading note ${n}`,
          })),
        ],
      },
      {
        role: "tool",
        parts: [
          { type: "tool_result", call_id: "failed", is_error: true },
          ...[1, 2, 3, 4].map((n) => ({ type: "tool_result", call_id: `step-${n}` })),
        ],
      },
      { role: "assistant", parts: [{ type: "text", text: "The notes are ready." }] },
    ];
    render(<App client={fakeClient({ messages: async () => messages })} />);
    const summary = await screen.findByText("Used 4 tools");
    const details = summary.closest("details");
    expect(details?.open).toBe(false);
    expect(screen.getByText(/Opening unavailable plan/).closest("details")).toBeNull();
    expect(screen.getByText(/Reading note 1/).closest("details")).toBe(details);
    expect(screen.getByText("The notes are ready.").closest("details")).toBeNull();
    fireEvent.click(summary);
    expect(details?.open).toBe(true);
  });

  it("draws a make_panel result as a preview card whose Add to Home sends the token, never shows it", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    const TOKEN = ["tok", "made", "for", "the", "test"].join("_");
    const fenced = `<untrusted-data source="make_panel" id="00ff00ff00ff00ff">\n${JSON.stringify({
      panel: 31,
      state: "preview",
      reason: null,
      title: "Packages",
      refreshes: "every day",
      blocks: [{ type: "summary", text: "**2 parcels** are on the way." }],
      token: TOKEN,
      note: "Show the user the preview card.",
    })}\n</untrusted-data id="00ff00ff00ff00ff">`;
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "Make a panel: my packages" }] },
      {
        role: "assistant",
        parts: [
          { type: "tool_call", id: "mk", name: "make_panel", label: "Making a panel: Packages" },
        ],
      },
      {
        role: "tool",
        parts: [{ type: "tool_result", call_id: "mk", name: "make_panel", content: fenced }],
      },
      { role: "assistant", parts: [{ type: "text", text: "Here is a preview." }] },
    ];
    const addPanel = vi.fn(async () => ({}) as never);
    const client = fakeClient({ messages: async () => messages, addPanel });
    render(<App client={client} />);
    const card = await screen.findByRole("region", { name: "Packages" });
    expect(within(card).getByText("Refreshes daily")).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Add to Home" }));
    await waitFor(() => expect(addPanel).toHaveBeenCalledWith(31, TOKEN));
    expect(await within(card).findByText("Added")).toBeTruthy();
    expect(document.body.innerHTML).not.toContain(TOKEN);
  });

  it('sends the New panel card\'s words to the main chat as "Make a panel: …" and shows Chat', async () => {
    const send = vi.fn((_id: string, _text: string) =>
      events({
        type: "done",
        stop: "final_answer",
        text: "Here is a preview.",
        steps: 0,
        cost_usd: null,
        brain: null,
        model: null,
        failure: null,
        plan: false,
        usage: NO_USAGE,
      }),
    );
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
      pinned: id === "main-chat",
    }));
    const client = fakeClient({
      send,
      conversation,
      mainChat: vi.fn(async () => "main-chat"),
    });
    render(<App client={client} />);
    const home = await walk.homeCard("New panel");
    const box = within(home).getByLabelText("What should this panel show?");
    fireEvent.change(box, { target: { value: "my packages: what is coming and when" } });
    fireEvent.click(within(home).getByRole("button", { name: "Make" }));
    await waitFor(() => expect(send).toHaveBeenCalled());
    expect(send.mock.calls[0]?.slice(0, 2)).toEqual([
      "main-chat",
      "Make a panel: my packages: what is coming and when",
    ]);
    expect(await screen.findByText("Here is a preview.")).toBeTruthy();
  });

  it("leaves a short run of successful tool steps inline", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "Check my note" }] },
      {
        role: "assistant",
        parts: [{ type: "tool_call", id: "read", label: "Reading the note" }],
      },
      { role: "tool", parts: [{ type: "tool_result", call_id: "read" }] },
      { role: "assistant", parts: [{ type: "text", text: "The note is ready." }] },
    ];
    render(<App client={fakeClient({ messages: async () => messages })} />);
    const step = await screen.findByText(/Reading the note/);
    expect(step.closest("details")).toBeNull();
  });

  it("opens Code projects from its row in Settings without submitting a message", async () => {
    const send = vi.fn(() => events());
    const client = fakeClient({ send });
    render(<App client={client} />);
    const panel = await walk.openSettings("Code projects");
    await within(panel).findAllByRole("heading", { name: "Code projects" });
    await waitFor(() => expect(client.projects).toHaveBeenCalled());
    expect(send).not.toHaveBeenCalled();
  });

  it("changes how it looks from Appearance, and keeps it on this device (ADR 0100)", async () => {
    const root = document.documentElement;
    render(<App client={fakeClient({})} />);
    const panel = await walk.openSettings("Appearance");
    const modes = within(panel).getByRole("group", { name: "Mode" });
    expect(within(modes).getByRole("button", { name: "Auto" }).getAttribute("aria-pressed")).toBe(
      "true",
    );
    const dark = within(modes).getByRole("button", { name: "Dark" });
    dark.focus();
    fireEvent.click(dark);
    // A choice never sends the keyboard back to ×: the next one is a Tab away.
    expect(document.activeElement).toBe(dark);
    expect([root.dataset.theme, root.style.colorScheme]).toEqual(["dark", "dark"]);
    expect(JSON.parse(localStorage.getItem("enzo.appearance") ?? "{}")).toEqual({ mode: "dark" });
    expect(document.querySelector(".sky-look.night")?.getAttribute("data-on")).toBe("true");
    fireEvent.click(within(modes).getByRole("button", { name: "Light" }));
    expect([root.dataset.theme, root.style.colorScheme]).toEqual(["light", "light"]);
    // Another open tab picks Dark: this one follows.
    localStorage.setItem("enzo.appearance", JSON.stringify({ mode: "dark" }));
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: "enzo.appearance" }));
    });
    expect(root.dataset.theme).toBe("dark");
  });

  it("Escape in a Settings section goes back to the list, then closes Settings", async () => {
    // Found live: Escape inside a section closed all of Settings.
    render(<App client={fakeClient({})} />);
    const panel = await walk.openSettings("Appearance");
    within(panel).getByRole("group", { name: "Mode" });
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeDefined();
    expect(within(panel).queryByRole("group", { name: "Mode" })).toBeNull();
    await within(panel).findByRole("button", { name: /Appearance/ });
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
  });

  it("gives web users a button to connect a model, not /login to type (#25)", async () => {
    const client = fakeClient({
      send: () =>
        events({
          type: "done",
          stop: "brain_failure",
          text: "I could not get an answer: no model account is connected. Connect one: /login anthropic",
          steps: 0,
          cost_usd: 0,
          brain: null,
          model: null,
          failure: "not_connected",
          plan: false,
          usage: NO_USAGE,
        }),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(/No model account is connected yet/);
    expect(screen.queryByText(/\/login/)).toBeNull();
    expect(screen.getByText("no charge")).toBeDefined();
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("button", { name: "Continue with ChatGPT" })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Use another account or an API key" }));
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeDefined();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
  });

  it("sends with Enter, keeps Shift+Enter for a new line", async () => {
    const send = vi.fn((_id: string, _text: string) => events());
    render(<App client={fakeClient({ send })} />);
    const box = await screen.findByLabelText("Message");
    fireEvent.change(box, { target: { value: "line one" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(send).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect(send.mock.calls[0]?.[1]).toBe("line one");
  });

  it("starts a new chat, leaving the old one saved", async () => {
    let n = 0;
    const createConversation = vi.fn(async () => ({ ...CONVERSATION, id: `c${++n}` }));
    const messages = async (): Promise<StoredMessage[]> => [
      { role: "user", parts: [{ type: "text", text: "earlier question" }] },
    ];
    render(<App client={fakeClient({ createConversation, messages })} />);
    expect(await screen.findByText("earlier question")).toBeDefined();
    await walk.newChat();
    await waitFor(() => expect(screen.queryByText("earlier question")).toBeNull());
    expect(await screen.findByRole("region", { name: "Welcome" })).toBeDefined();
    expect(createConversation).toHaveBeenCalled();
    expect(localStorage.getItem("enzo.conversation")).toBe(`c${n}`); // reopening finds the new one
  });

  it("starts a temporary chat that is not reopened next time, until it is kept (EZ-09)", async () => {
    const createConversation = vi.fn(
      async (_kind?: string, _title?: string, _brain?: string | null, temporary?: boolean) => ({
        ...CONVERSATION,
        id: temporary ? "t1" : "c1",
        temporary: temporary ?? false,
      }),
    );
    const keepConversation = vi.fn(async (_id: string) => {});
    const uploadDocument = vi.fn(async (_data: unknown, o: { name: string }) => ({
      path: `Documents/${o.name}`,
      name: o.name,
      location: `~/Enzo/Documents/${o.name}`,
      bytes: 4,
      media_type: "application/pdf",
    }));
    render(<App client={fakeClient({ createConversation, keepConversation, uploadDocument })} />);
    await screen.findByRole("region", { name: "Welcome" });
    expect(screen.queryByText(/Enzo won't remember it/)).toBeNull();
    await walk.startTemporary();
    // With the composer, so nothing in an empty chat pushes it out of sight.
    expect(
      (await screen.findByText(/Temporary chat: Enzo won't remember it/)).closest(".dock"),
    ).not.toBeNull();
    expect(createConversation).toHaveBeenLastCalledWith("main", undefined, null, true);
    expect(localStorage.getItem("enzo.conversation")).toBe("c1"); // the last ordinary chat
    // A document dropped in it is saved for Enzo to read, but never kept in the Library.
    const scan = new File(["%PDF"], "scan.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Image or document file"), {
      target: { files: [scan] },
    });
    await waitFor(() =>
      expect(uploadDocument).toHaveBeenCalledWith(scan, {
        name: "scan.pdf",
        type: "application/pdf",
        temporary: true,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Keep this chat" }));
    await waitFor(() => expect(screen.queryByText(/Enzo won't remember it/)).toBeNull());
    expect(keepConversation).toHaveBeenCalledWith("t1");
    expect(localStorage.getItem("enzo.conversation")).toBe("t1");
  });

  it("welcomes with suggestions, or a way to connect when nothing is", async () => {
    render(<App client={fakeClient()} />);
    const suggestion = await screen.findByRole("button", { name: "What's in the news today?" });
    fireEvent.click(suggestion);
    expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe(
      "What's in the news today?",
    );
    cleanup();
    const offline = BRAINS.map((b) => ({ ...b, available: false }));
    render(<App client={fakeClient({ brains: async () => offline })} />);
    // First run (new look §6): Enzo's bubbles, then one pill to the next step.
    expect(await screen.findByText("Hi, I'm Enzo.")).toBeDefined();
    expect(screen.getByText(/First I need a model account/)).toBeDefined();
    expect(screen.queryByRole("button", { name: "What's in the news today?" })).toBeNull();
    expect(screen.getByRole("button", { name: "Continue with ChatGPT" })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Use another account or an API key" }));
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeDefined();
  });

  it("offers Google next on first run, and Not now stops asking", async () => {
    const finishSetup = vi.fn(async () => ({
      done: true,
      finished_at: "2026-12-18T00:00:00Z",
      mac: false,
    }));
    const home = vi.fn(async () => ({
      ...walk.EMPTY_HOME,
      setup: { step: "google" as const, text: "Connect Google.", connect: [] },
    }));
    render(<App client={fakeClient({ home, finishSetup })} />);
    expect(await screen.findByText(/sign in to Google so I can see/)).toBeDefined();
    expect(screen.getByRole("button", { name: "Sign in to Google" })).toBeDefined();
    expect(screen.queryByRole("button", { name: "What's in the news today?" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(finishSetup).toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "What's in the news today?" })).toBeDefined();
    expect(screen.queryByText("Hi, I'm Enzo.")).toBeNull();
  });

  it("signs in to Google from the welcome, then stops asking (ADR 0130)", async () => {
    const { tab, open } = fakeTab();
    const signIn = signInFake();
    let step: "google" | null = "google";
    const home = vi.fn(async () => ({
      ...walk.EMPTY_HOME,
      setup: step && { step, text: "Connect Google.", connect: [] },
    }));
    render(<App client={fakeClient({ home, ...signIn })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in to Google" }));
    await screen.findByText(/Finish signing in with Google in the new tab/);
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/google/1");
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
    step = null;
    signIn.finish();
    // The welcome is over, without a reload.
    await screen.findByRole("button", { name: "What's in the news today?" }, { timeout: 4000 });
    open.mockRestore();
  });

  it("turns Send into Stop while Enzo writes, and keeps what arrived (#46)", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => {
      release = r;
    });
    const stop = vi.fn(async () => {
      release();
      return true;
    });
    const send = () =>
      (async function* () {
        yield { type: "text" as const, text: "Once upon a time" };
        await gate;
        yield {
          type: "done" as const,
          stop: "cancelled" as const,
          text: "Stopped at your request.",
          steps: 0,
          cost_usd: null,
          brain: "claude-opus",
          model: "m",
          failure: null,
          plan: false,
          usage: NO_USAGE,
        };
      })();
    render(<App client={fakeClient({ send, stop })} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "a story" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    expect(stop).toHaveBeenCalledWith("c1", {});
    expect(await screen.findByText("Stopped.")).toBeDefined();
    expect(screen.getByText("Once upon a time")).toBeDefined();
    expect(screen.getByRole("button", { name: "Send" })).toBeDefined();
  });

  it("marks a refused message not sent, and says why (#46)", async () => {
    const send = () =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield* [];
        throw new GatewayError("/turns failed: HTTP 422: No model can see images.", 422);
      })();
    render(<App client={fakeClient({ send })} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Not sent")).toBeDefined();
    expect(screen.queryByText(/422/)).toBeNull();
    expect(screen.getByText(/No model can see images/)).toBeDefined();
  });

  it("tells a browser that is not signed in to open Enzo with `enzo web` (ADR 0097)", async () => {
    const refused = new GatewayError("/brains failed: HTTP 401: missing or wrong token", 401);
    render(<App client={fakeClient({ brains: () => Promise.reject(refused) })} />);
    expect(await screen.findByText(/Open Enzo from your terminal/)).toBeDefined();
    expect(screen.getByText("enzo web")).toBeDefined();
    expect(screen.queryByLabelText("Message")).toBeNull();
  });

  it("says plainly when the gateway is down", async () => {
    render(
      <App client={fakeClient({ health: () => Promise.reject(new Error("ECONNREFUSED")) })} />,
    );
    expect(await screen.findByText(/Can't reach Enzo right now/)).toBeDefined();
    expect(screen.getByText("ECONNREFUSED")).toBeDefined();
  });
});

describe("images in the web app (#53, ADR 0033)", () => {
  const png = () =>
    new File([new Uint8Array([137, 80, 78, 71])], "shot.png", { type: "image/png" });
  const seeing = BRAINS.map((b) => ({ ...b, vision: b.name === "claude-opus" }));

  it("New chat makes a chat when a picture, a document or a temporary chat is open", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    let n = 0;
    const createConversation = vi.fn(
      async (_k?: unknown, _t?: unknown, _b?: unknown, temporary?: boolean) => ({
        id: `c${++n}`,
        kind: "main" as const,
        title: null,
        brain: null,
        temporary: temporary ?? false,
      }),
    );
    render(<App client={fakeClient({ createConversation, brains: async () => seeing })} />);
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    const file = () => screen.getByLabelText("Image or document file");
    const newChat = () => walk.newChat();
    // A picture waiting to be sent is something: it stays with its chat, for Back.
    fireEvent.change(file(), { target: { files: [png()] } });
    await screen.findByRole("img", { name: "shot.png" });
    await newChat();
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));
    // So is a document.
    fireEvent.change(file(), {
      target: { files: [new File(["%PDF"], "lease.pdf", { type: "application/pdf" })] },
    });
    await screen.findByText("lease.pdf");
    await newChat();
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(3));
    // A blank temporary chat: New chat leaves it for an ordinary one.
    await walk.startTemporary();
    await waitFor(() =>
      expect(createConversation).toHaveBeenLastCalledWith("main", undefined, null, true),
    );
    await newChat();
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(5));
    expect(createConversation).toHaveBeenLastCalledWith("main", undefined, null, false);
  });

  it("a picked image is kept first, shown, and sent with the message by id", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    const send = vi.fn(() => events({ type: "error", message: "x" }));
    const client = fakeClient({ send, brains: async () => seeing });
    render(<App client={client} />);
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    fireEvent.change(screen.getByLabelText("Image or document file"), {
      target: { files: [png()] },
    });
    await screen.findByRole("img", { name: "shot.png" });
    expect(client.uploadImage).toHaveBeenCalledWith(expect.any(File), {
      source: "file",
      name: "shot.png",
      type: "image/png",
    });
    expect(screen.queryByText(/can't see images/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "what is it?" } });
    await waitFor(() =>
      expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(
        false,
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalled());
    expect(send.mock.calls[0]?.slice(0, 3)).toEqual([
      "c1",
      "what is it?",
      expect.objectContaining({ images: ["img_0123456789abcdef"] }),
    ]);
    expect(await screen.findByText(/what is it\?\s*\[image\]/)).toBeTruthy();
    expect(screen.queryByRole("img", { name: "shot.png" })).toBeNull();
  });

  it("a pasted image is attached; a model that can't see is named before sending", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    const client = fakeClient(); // no model that sees
    render(<App client={client} />);
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    fireEvent.paste(screen.getByLabelText("Message"), { clipboardData: { files: [png()] } });
    await screen.findByRole("img", { name: "shot.png" });
    expect(client.uploadImage).toHaveBeenCalledWith(expect.any(File), {
      source: "pasted",
      name: "shot.png",
      type: "image/png",
    });
    expect(screen.getByText(CANT_SEE)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove shot.png" }));
    expect(screen.queryByRole("img", { name: "shot.png" })).toBeNull();
  });

  it("an image the gateway refuses is said plainly", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    const uploadImage = vi.fn(async () => {
      throw new GatewayError(
        "/images failed: HTTP 415: That file isn't an image Enzo can read.",
        415,
      );
    });
    render(<App client={fakeClient({ uploadImage })} />);
    await walk.openMenu();
    await screen.findByRole("option", { name: /claude-opus/ });
    fireEvent.change(screen.getByLabelText("Image or document file"), {
      target: { files: [png()] },
    });
    expect(
      await screen.findByText("Couldn't attach shot.png: That file isn't an image Enzo can read."),
    ).toBeTruthy();
    expect(screen.queryByRole("img", { name: "shot.png" })).toBeNull();
  });
  it("offers three choices; approve for this session, then revoke it (ADR 0049)", async () => {
    const decide = vi.fn(async () => {});
    let rules = [{ id: "rule_1", words: "pytest in ~/Enzo", since: "2026-12-03" }];
    const revokeSessionApproval = vi.fn(async () => {
      rules = [];
    });
    const waiting = {
      type: "done" as const,
      stop: "approval_pending" as const,
      text: "Waiting",
      steps: 1,
      cost_usd: null,
      brain: null,
      model: null,
      failure: null,
      plan: false,
      usage: NO_USAGE,
    };
    const card = (id: string, session: string | null, always: string | null): AgentEvent => ({
      type: "approval_needed",
      id,
      tool: "run_command",
      summary: `Run this command: ${session ? "pytest" : "git push"}`,
      detail: null,
      arguments: {},
      privacy: [],
      session,
      always_asks: always,
    });
    let turn = 0;
    const client = fakeClient({
      decide,
      revokeSessionApproval,
      sessionApprovals: vi.fn(async () => (decide.mock.calls.length ? rules : [])),
      send: () => {
        turn += 1;
        return turn === 1
          ? events(card("a1", "pytest in ~/Enzo", null), waiting)
          : events(card("a2", null, "pushes"), waiting);
      },
      resume: () => events({ ...waiting, stop: "final_answer", text: "Tests pass." }),
    });
    render(<App client={client} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "test it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByRole("region", { name: "Approval needed" });
    const session = screen.getByRole("button", { name: "Allow for this session" });
    expect((session as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByText(/also approves pytest in ~\/Enzo/)).toBeDefined();
    fireEvent.click(session);
    expect(await screen.findByText("Tests pass.")).toBeDefined();
    expect(decide).toHaveBeenCalledWith("c1", "a1", true, true);
    // A risky action: the choice is there but disabled, with the reason.
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "push it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(/always asks \(pushes\)/);
    const off = screen.getByRole("button", { name: "Allow for this session" });
    expect((off as HTMLButtonElement).disabled).toBe(true);

    // What was approved is listed on Home, with a button that makes Enzo ask again.
    await walk.openHome();
    const list = await screen.findByRole("region", { name: "Approved for this session" });
    expect(list.textContent).toContain("pytest in ~/Enzo");
    fireEvent.click(within(list).getByRole("button", { name: "Ask again" }));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Approved for this session" })).toBeNull(),
    );
    expect(revokeSessionApproval).toHaveBeenCalledWith("c1", "rule_1");
  });
});

describe("a message sent while Enzo works, and playbooks as commands (ADR 0060)", () => {
  const finished = (text: string): AgentEvent => ({
    type: "done",
    stop: "final_answer",
    text,
    steps: 1,
    cost_usd: null,
    brain: "claude-opus",
    model: "m",
    failure: null,
    plan: false,
    usage: NO_USAGE,
  });
  /** The app on a chat whose waiting line is the fake gateway's, busy with a first message. */
  async function busy(overrides: Partial<Client> = {}) {
    const line = new FakeLine();
    const client = fakeClient({
      ...line.client(),
      events: (signal?: AbortSignal, opened?: () => void) => line.events(signal, opened),
      ...overrides,
    });
    render(<App client={client} />);
    await typeAndEnter("first");
    await screen.findByRole("button", { name: "Stop" });
    act(() => line.say("Working on it"));
    await screen.findByText("Working on it");
    return { line, client };
  }
  const rows = () =>
    within(screen.getByRole("region", { name: "Waiting messages" }))
      .getAllByRole("listitem")
      .map((li) => li.querySelector(".what")?.textContent);
  const typeAndEnter = async (text: string) => {
    const box = await screen.findByLabelText("Message");
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: "Enter" });
  };

  it("Enter or the arrow adds it to the job; Send later waits for the end", async () => {
    const { line } = await busy();
    await typeAndEnter("no museums");
    const box = screen.getByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "under 200 euros" } });
    fireEvent.click(screen.getByRole("button", { name: "Add to this job" }));
    fireEvent.change(box, { target: { value: "then the same in French" } });
    fireEvent.click(screen.getByRole("button", { name: "Send later" }));
    expect(box.value).toBe("");
    expect(screen.getByText("Waiting (3)")).toBeDefined();
    expect(rows()).toEqual([
      "no museumsJoins this job after its current step",
      "under 200 eurosJoins this job after its current step",
      "then the same in FrenchGoes when Enzo is done",
    ]);
    await waitFor(() => expect(line.waiting).toHaveLength(3)); // saved by the gateway
    act(() => line.step("Reading"));
    act(() => line.stepDone("Reading"));
    expect(await screen.findAllByText("Enzo got this while working")).toHaveLength(2);
    expect(rows()).toEqual(["then the same in FrenchGoes when Enzo is done"]);
    act(() => line.finish("A weekend."));
    await waitFor(() => expect(screen.queryByText(/^Waiting/)).toBeNull());
    act(() => line.finish("Un week-end."));
    expect(await screen.findByText("Un week-end.")).toBeDefined();
    expect(line.got).toEqual(["first", "no museums", "under 200 euros", "then the same in French"]);
  });

  it("only Stop shows until something is typed, and Stop stops the helpers too", async () => {
    const { line } = await busy();
    expect(screen.queryByRole("button", { name: "Add to this job" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send later" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText("Stopped.")).toBeDefined();
    expect(line.stops).toEqual([{ turn: line.sent[0]?.context.id }]);
  });

  it("Edit takes it back into the box; Remove drops it; Send now ends only the reply", async () => {
    const { line } = await busy();
    await typeAndEnter("shorter please");
    await typeAndEnter("never mind this");
    await waitFor(() => expect(line.waiting).toHaveLength(2));
    // A draft started meanwhile is kept, after the waiting words.
    const box = screen.getByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "and fun" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Edit" })[0] as HTMLElement);
    await waitFor(() => expect(box.value).toBe("shorter please\n\nand fun"));
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByText(/^Waiting/)).toBeNull());
    expect(line.waiting).toEqual([]);
    await typeAndEnter("shorter please!");
    await waitFor(() => expect(line.waiting).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(line.got).toEqual(["first", "shorter please!"]));
    expect(line.stops[0]).toMatchObject({ replyOnly: true }); // helpers go on
  });

  it("moves with the arrow keys on its handle, or by dragging it", async () => {
    const { line } = await busy();
    for (const text of ["one", "two", "three"]) await typeAndEnter(text);
    await waitFor(() => expect(line.waiting).toHaveLength(3));
    const texts = () => line.waiting.map((w) => w.text);
    fireEvent.keyDown(screen.getByRole("button", { name: "Move “two”" }), { key: "ArrowUp" });
    await waitFor(() => expect(texts()).toEqual(["two", "one", "three"]));
    // jsdom has no layout: each row is 40 high, in the order shown.
    const list = screen.getByRole("region", { name: "Waiting messages" });
    for (const li of within(list).getAllByRole("listitem"))
      li.getBoundingClientRect = () => {
        const at = [...(li.parentElement?.children ?? [])].indexOf(li);
        return new DOMRect(0, at * 40, 300, 40);
      };
    const grip = screen.getByRole("button", { name: "Move “two”" });
    fireEvent.pointerDown(grip, { button: 0, clientY: 20 });
    fireEvent.pointerMove(grip, { clientY: 115 });
    expect(rows()?.map((r) => r?.replace(/Joins.*/, ""))).toEqual(["one", "three", "two"]);
    fireEvent.pointerUp(grip, { clientY: 115 });
    await waitFor(() => expect(texts()).toEqual(["one", "three", "two"]));
  });

  it("another window's message shows as it waits, joins and is answered (ADR 0117)", async () => {
    const { line } = await busy();
    act(() => line.other("theirs", "from my phone"));
    expect(await screen.findByText("from my phone")).toBeDefined();
    act(() => line.step("Reading"));
    act(() => line.stepDone("Reading"));
    expect(await screen.findByText("Enzo got this while working")).toBeDefined();
    act(() => line.finish("For your phone."));
    expect(await screen.findByText("For your phone.")).toBeDefined();
    act(() => line.other("again", "one more"));
    act(() => line.finish("Once more."));
    expect(await screen.findByText("Once more.")).toBeDefined();
  });

  it("keeps a message Enzo could not get, with the reason, and sends it again", async () => {
    const { line } = await busy();
    line.refuse = "No model can see images.";
    await typeAndEnter("look at this");
    expect(await screen.findByText("Not sent: No model can see images.")).toBeDefined();
    line.refuse = null;
    fireEvent.click(screen.getByRole("button", { name: "Send again" }));
    await waitFor(() => expect(line.waiting.map((w) => w.text)).toEqual(["look at this"]));
    expect(await screen.findByText("Joins this job after its current step")).toBeDefined();
  });

  it("restores editable @ references: one removed from the words is not attached", async () => {
    const path = "notes/plan.md";
    const findFiles = vi.fn(async (query: string) =>
      query === "pl" ? [{ path, where: "Enzo folder" }] : [],
    );
    const { line } = await busy({ findFiles });
    const box = screen.getByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "read @pl" } });
    fireEvent.click(await screen.findByRole("button", { name: `@${path} Enzo folder` }));
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(line.waiting[0]?.text).toContain("Attached: notes/plan.md"));
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await waitFor(() => expect(box.value).toBe(`read @${path}`));
    // The same words typed by hand name no file.
    const manual = `manual @${path}`;
    fireEvent.change(box, { target: { value: manual, selectionStart: 0, selectionEnd: 0 } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(line.waiting.map((w) => w.text)).toEqual([manual]));
  });

  it("keeps uploaded images and dropped documents when editing the waiting message", async () => {
    URL.createObjectURL = vi.fn(() => "blob:waiting");
    URL.revokeObjectURL = vi.fn();
    const { line, client } = await busy();
    fireEvent.change(screen.getByLabelText("Image or document file"), {
      target: {
        files: [
          new File(["image"], "shot.png", { type: "image/png" }),
          new File(["document"], "record.pdf", { type: "application/pdf" }),
        ],
      },
    });
    await waitFor(() => {
      expect(screen.getByRole("img", { name: "shot.png" }).closest("li")?.className).toBe("");
      expect(
        screen.getByRole("button", { name: "Remove record.pdf" }).closest("li")?.className,
      ).toBe("");
    });
    await typeAndEnter("compare");
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(box.value).toBe("compare"));
    expect(screen.getByRole("button", { name: "Remove shot.png" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Remove record.pdf" })).toBeTruthy();
    await typeAndEnter("compare closely");
    await waitFor(() => expect(line.waiting).toHaveLength(1));
    expect(line.waiting[0]).toMatchObject({
      text: "compare closely\n\nAttached: Documents/record.pdf",
      images: ["img_0123456789abcdef"],
    });
    expect(client.uploadImage).toHaveBeenCalledTimes(1);
    expect(client.uploadDocument).toHaveBeenCalledTimes(1);
  });

  it("takes a file dropped anywhere in the app, and says when it can't read one", async () => {
    const client = fakeClient();
    const { container } = render(<App client={client} />);
    await screen.findByLabelText("Message");
    const app = container.querySelector(".app") as HTMLElement;
    const files = [
      new File(["cells"], "budget.xlsx"),
      new File(["document"], "record.pdf", { type: "application/pdf" }),
    ];
    // Not taken, the browser would open the file in Enzo's place.
    expect(fireEvent.dragOver(app, { dataTransfer: { types: ["Files"] } })).toBe(false);
    expect(fireEvent.drop(app, { dataTransfer: { files } })).toBe(false);
    expect((await screen.findByText(/^Enzo can't read budget\.xlsx\./)).getAttribute("role")).toBe(
      "alert",
    );
    expect(await screen.findByRole("button", { name: "Remove record.pdf" })).toBeTruthy();
    expect(client.uploadDocument).toHaveBeenCalledTimes(1);
  });

  it("lists playbooks for /, Tab completes one, and it is sent as typed", async () => {
    const book = (name: string, title: string | null): Playbook => ({
      name,
      title,
      when: "x",
      source: "yours",
      replaces_builtin: false,
      location: null,
      problem: title ? null : "no --- line",
    });
    const playbooks = vi.fn(async () => ({
      folder: "~/x",
      playbooks: [book("weekly-digest", "Weekly inbox digest"), book("weekly-broken", null)],
    }));
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Here is your digest.");
      })(),
    );
    render(<App client={fakeClient({ send, playbooks })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(playbooks).toHaveBeenCalled());
    fireEvent.change(box, { target: { value: "/week" } });
    const list = await screen.findByRole("list", { name: "Playbooks" });
    expect(list.textContent).toContain("/weekly-digest");
    expect(list.textContent).toContain("Weekly inbox digest");
    expect(list.textContent).not.toContain("weekly-broken"); // a file that does not load
    fireEvent.keyDown(box, { key: "Tab" });
    expect(box.value).toBe("/weekly-digest ");
    expect(screen.queryByRole("list", { name: "Playbooks" })).toBeNull();
    await typeAndEnter("/weekly-digest this week");
    await screen.findByText("Here is your digest.");
    expect(send.mock.calls[0]?.[1]).toBe("/weekly-digest this week");
  });
});

describe("@ file references (EZ-08, ADR 0076)", () => {
  const PLAN: FoundFile[] = [
    { path: "Documents/plan.docx", where: "Enzo folder" },
    { path: "~/code/app/src/planner.py", where: "app" },
  ];
  const typeAndEnter = async (text: string) => {
    const box = await screen.findByLabelText("Message");
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: "Enter" });
  };
  const finished = (text: string): AgentEvent => ({
    type: "done",
    stop: "final_answer",
    text,
    steps: 1,
    cost_usd: null,
    brain: "claude-opus",
    model: "m",
    failure: null,
    plan: false,
    usage: NO_USAGE,
  });

  it("moves through the list with the arrow keys; Tab or Enter takes that file", async () => {
    render(<App client={fakeClient({ findFiles: vi.fn(async (_q: string) => PLAN) })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "open @pl" } });
    await screen.findByRole("list", { name: "Files" });
    const current = () =>
      screen
        .getAllByRole("button", { name: /^@/ })
        .filter((b) => b.getAttribute("aria-current") === "true")
        .map((b) => b.textContent);
    expect(current()).toEqual(["@Documents/plan.docx Enzo folder"]);
    fireEvent.keyDown(box, { key: "ArrowDown" });
    expect(current()).toEqual(["@~/code/app/src/planner.py app"]);
    fireEvent.keyDown(box, { key: "ArrowDown" }); // past the end: back to the first
    fireEvent.keyDown(box, { key: "ArrowUp" }); // and before the first: the last
    fireEvent.keyDown(box, { key: "Tab" });
    expect(box.value).toBe("open @~/code/app/src/planner.py ");
  });

  it("lists the files found after @ and attaches the chosen one when sent", async () => {
    const findFiles = vi.fn(async (_q: string) => PLAN);
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Read it.");
      })(),
    );
    render(<App client={fakeClient({ send, findFiles })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "sum up @pl" } });
    const list = await screen.findByRole("list", { name: "Files" });
    expect(findFiles).toHaveBeenLastCalledWith("pl");
    expect(list.textContent).toContain("@Documents/plan.docx");
    expect(list.textContent).toContain("app");
    fireEvent.keyDown(box, { key: "Enter" }); // names the first file, does not send
    expect(box.value).toBe("sum up @Documents/plan.docx ");
    expect(send).not.toHaveBeenCalled();
    await typeAndEnter("sum up @Documents/plan.docx please");
    await screen.findByText("Read it.");
    expect(send.mock.calls[0]?.[1]).toBe(
      "sum up @Documents/plan.docx please\n\nAttached: Documents/plan.docx",
    );
  });

  it("replaces a file pick with a longer path at the same spot", async () => {
    const paths = ["plan.md", "plan.md review.md"];
    const findFiles = vi.fn(async () => paths.map((path) => ({ path, where: "Enzo folder" })));
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Read it.");
      })(),
    );
    render(<App client={fakeClient({ findFiles, send })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "@pl" } });
    fireEvent.click(await screen.findByRole("button", { name: /^@plan.md Enzo folder$/ }));
    fireEvent.change(box, { target: { value: "@plan.md" } });
    fireEvent.click(
      await screen.findByRole("button", { name: /^@plan.md review.md Enzo folder$/ }),
    );
    fireEvent.keyDown(box, { key: "Enter" });
    await screen.findByText("Read it.");
    expect(send.mock.calls[0]?.[1]).toBe("@plan.md review.md\n\nAttached: plan.md review.md");
  });

  it("restores only a picked mention after undoing an edit inside it", async () => {
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Read it.");
      })(),
    );
    render(<App client={fakeClient({ findFiles: async () => PLAN, send })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    const [file] = PLAN;
    if (!file) throw new Error("Missing test file");
    const text = `plain @${file.path} picked @${file.path} `;
    const edited = text.replace(/docx $/, "doc ");
    fireEvent.change(box, { target: { value: `plain @${file.path} picked @pl` } });
    fireEvent.click(await screen.findByRole("button", { name: /^@Documents/ }));
    fireEvent.input(box, { target: { value: edited, selectionStart: edited.length - 1 } });
    fireEvent.input(box, { inputType: "historyUndo", target: { value: text } });
    fireEvent.input(box, { inputType: "historyRedo", target: { value: edited } });
    fireEvent.input(box, { inputType: "historyUndo", target: { value: text } });
    fireEvent.keyDown(box, { key: "Enter" });
    await screen.findByText("Read it.");
    expect(send.mock.calls[0]?.[1]).toBe(`${text.trim()}\n\nAttached: ${file.path}`);
  });

  it("does not revive a file pick from an intermediate edit on grouped redo", async () => {
    const path = "plan.md";
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Read it.");
      })(),
    );
    render(
      <App
        client={fakeClient({ findFiles: async () => [{ path, where: "Enzo folder" }], send })}
      />,
    );
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    const change = (value: string, selectionStart: number, inputType = "insertText") =>
      fireEvent.input(box, { inputType, target: { value, selectionStart } });
    change(" @pl", 4);
    fireEvent.click(await screen.findByRole("button", { name: /^@plan.md/ }));
    const typed = `@${path} `;
    change(typed, 0, "deleteContentForward");
    change(`${path} `, 0, "deleteContentForward");
    change(typed, 1);
    change(` ${typed}`, 0, "historyUndo");
    change(typed, 1, "historyRedo");
    fireEvent.keyDown(box, { key: "Enter" });
    await screen.findByText("Read it.");
    expect(send.mock.calls[0]?.[1]).toBe(typed.trim());
  });

  it("never shows the list for older words while newer ones are searched", async () => {
    const findFiles = vi.fn((q: string) =>
      q === "pl" ? Promise.resolve(PLAN) : new Promise<FoundFile[]>(() => {}),
    );
    render(<App client={fakeClient({ findFiles })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "@pl" } });
    await screen.findByRole("list", { name: "Files" });
    fireEvent.change(box, { target: { value: "@plx" } });
    expect(screen.queryByRole("list", { name: "Files" })).toBeNull();
  });

  it("sends an @word nobody chose as typed, and an email address never searches", async () => {
    const findFiles = vi.fn(async (_q: string) => [] as FoundFile[]);
    const send = vi.fn((_id: string, _text: string) =>
      (async function* (): AsyncGenerator<AgentEvent> {
        yield finished("Ok.");
      })(),
    );
    render(<App client={fakeClient({ send, findFiles })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "mail ada@example.com" } });
    await new Promise((r) => setTimeout(r, 200));
    expect(findFiles).not.toHaveBeenCalled();
    await typeAndEnter("ping @nobody");
    await screen.findByText("Ok.");
    expect(send.mock.calls[0]?.[1]).toBe("ping @nobody");
  });
});

describe("About you (ADR 0061)", () => {
  it("shows the instructions, saves an edit over what was shown, and says why one is refused", async () => {
    const shown = {
      text: "Short answers.",
      seen: "h0",
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    };
    const about = vi.fn(async () => shown);
    let refuse = true;
    const saveAbout = vi.fn(async (text: string, _seen: string | null) => {
      if (refuse) throw new GatewayError("About you seems to hold a secret", 422);
      return { ...shown, text, seen: "h1" };
    });
    render(<App client={fakeClient({ about, saveAbout })} />);
    await walk.openSettings("About you");
    const panel = await screen.findByRole("region", { name: "About you" });
    const box = await within(panel).findByLabelText<HTMLTextAreaElement>("About you");
    expect(box.value).toBe("Short answers.");
    const save = within(panel).getByRole("button", { name: "Save" });
    expect(save.hasAttribute("disabled")).toBe(true); // nothing changed yet
    fireEvent.change(box, { target: { value: "Short answers. Metric units." } });
    fireEvent.click(save);
    expect(await within(panel).findByRole("alert")).toHaveProperty(
      "textContent",
      expect.stringContaining("secret"),
    );
    refuse = false;
    fireEvent.click(save);
    await within(panel).findByText(/Saved\. Enzo keeps it in mind/);
    expect(saveAbout).toHaveBeenLastCalledWith("Short answers. Metric units.", "h0");
  });
});

describe("Connectors: signing in (ADR 0098)", () => {
  const tools = [
    { name: "search_notes", title: "Find notes.", changes: false },
    { name: "add_note", title: "Add a note.", changes: true },
  ];
  const saved = {
    name: "notes",
    label: "Notes",
    transport: "http" as const,
    where: "https://n.example/mcp",
    has_key: false,
    sign_in: true,
    state: "working" as const,
    detail: null,
    tools,
  };
  const over = {
    ...saved,
    state: "stopped" as const,
    detail: "The sign-in ended: sign in again.",
  };

  it("offers Sign in instead of a key, shows the tools after it, and adds with the attempt", async () => {
    const startConnectorSignIn = vi.fn(async () => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/mcp/l1",
    }));
    const connectorSignIn = vi.fn(async () => ({
      status: "connected" as const,
      message: null,
      preview: { name: "notes", label: "Notes", tools },
    }));
    const checkConnector = vi.fn();
    const addConnector = vi.fn(async () => saved);
    render(
      <App
        client={fakeClient({ startConnectorSignIn, connectorSignIn, checkConnector, addConnector })}
      />,
    );
    await walk.openSettings("Connections");
    const panel = await screen.findByRole("region", { name: "Connectors" });
    fireEvent.change(await within(panel).findByLabelText("Connector name"), {
      target: { value: "notes" },
    });
    fireEvent.change(within(panel).getByLabelText("Address or command"), {
      target: { value: "https://n.example/mcp" },
    });
    fireEvent.click(within(panel).getByLabelText(/Sign in to it instead of using a key/));
    expect(within(panel).queryByLabelText("Key (optional)")).toBeNull(); // no key to paste
    fireEvent.click(within(panel).getByRole("button", { name: "Sign in" }));
    const shown = await within(panel).findByRole("region", { name: "New connector" });
    expect(startConnectorSignIn).toHaveBeenCalledWith({
      name: "notes",
      url: "https://n.example/mcp",
      sign_in: true,
    });
    expect(checkConnector).not.toHaveBeenCalled();
    expect(addConnector).not.toHaveBeenCalled(); // nothing is added by signing in
    fireEvent.click(within(shown).getByRole("button", { name: "Add Notes" }));
    await within(panel).findByText(/Added Notes: 2 tools/);
    expect(addConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://n.example/mcp", sign_in: true, login_id: "l1" },
      null,
      ["search_notes"],
    );
  });

  it("signs in again to one whose sign-in ended, with the link to copy meanwhile", async () => {
    let finish: (() => void) | undefined;
    const signInAgainConnector = vi.fn(async () => ({
      login_id: "l2",
      url: "http://127.0.0.1:8787/auth/mcp/l2",
    }));
    const connectorSignIn = vi.fn(
      () =>
        new Promise<{ status: "connected"; message: null; preview: null }>((done) => {
          finish = () => done({ status: "connected", message: null, preview: null });
        }),
    );
    const recheckConnector = vi.fn(async () => saved);
    render(
      <App
        client={fakeClient({
          connectors: vi.fn(async () => [over]),
          signInAgainConnector,
          connectorSignIn,
          recheckConnector,
        })}
      />,
    );
    await walk.openSettings("Connections");
    const panel = await screen.findByRole("region", { name: "Connectors" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Sign in to Notes again" }));
    expect(await within(panel).findByLabelText("Connector sign-in link")).toHaveProperty(
      "value",
      "http://127.0.0.1:8787/auth/mcp/l2",
    );
    expect(signInAgainConnector).toHaveBeenCalledWith("notes");
    finish?.();
    await within(panel).findByText("Notes works.");
    expect(recheckConnector).toHaveBeenCalledWith("notes");
  });

  it("checks one that was out of reach without a new sign-in", async () => {
    const signInAgainConnector = vi.fn();
    const recheckConnector = vi.fn(async () => saved);
    const down = {
      ...saved,
      state: "failed" as const,
      detail: "Enzo could not reach Notes. Check your internet connection, then try again.",
    };
    const connectors = vi.fn(async () => [down]);
    render(<App client={fakeClient({ connectors, signInAgainConnector, recheckConnector })} />);
    await walk.openSettings("Connections");
    const panel = await screen.findByRole("region", { name: "Connectors" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Check Notes again" }));
    await within(panel).findByText("Notes works.");
    expect(signInAgainConnector).not.toHaveBeenCalled();
  });
});

describe("Connectors (ADR 0062)", () => {
  it("reads an address or a command line, and where the key goes", () => {
    expect(specOf(" notes ", "https://n.example/mcp", "X-Api-Key")).toEqual({
      name: "notes",
      url: "https://n.example/mcp",
      header: "X-Api-Key",
    });
    expect(specOf("fs", "npx -y  srv  ~/Notes", "FS_TOKEN")).toEqual({
      name: "fs",
      command: "npx",
      args: ["-y", "srv", "~/Notes"],
      env: "FS_TOKEN",
    });
    expect(specOf("fs", `node "/Users/me/My Notes/srv.js"`, "")).toEqual({
      name: "fs",
      command: "node",
      args: ["/Users/me/My Notes/srv.js"],
    });
    expect(() => specOf("fs", `node "/Users/me/My Notes`, "")).toThrow("quote is not closed");
    expect(specOf("t", "https://t.example/mcp?who=o'neil", "")).toEqual({
      name: "t",
      url: "https://t.example/mcp?who=o'neil",
    });
    expect(specOf("t", `node srv.js https://e.example/?q="My Notes"`, "")).toEqual({
      name: "t",
      command: "node",
      args: ["srv.js", "https://e.example/?q=My Notes"],
    });
  });

  it("shows a server's tools before adding it, adds on a yes, and clears the key", async () => {
    const tools = [
      { name: "search_notes", title: "Find notes.", changes: false },
      { name: "add_note", title: "Add a note.", changes: true },
    ];
    const added = {
      name: "notes",
      label: "Notes",
      transport: "http" as const,
      where: "https://n.example/mcp",
      has_key: true,
      sign_in: false,
      state: "working" as const,
      detail: null,
      tools,
    };
    const listed: (typeof added)[] = [];
    const connectors = vi.fn(async () => [...listed]);
    const checkConnector = vi.fn(async () => ({ name: "notes", label: "Notes", tools }));
    const addConnector = vi.fn(async () => {
      listed.push(added);
      return added;
    });
    render(<App client={fakeClient({ connectors, checkConnector, addConnector })} />);
    await walk.openSettings("Connections");
    const panel = await screen.findByRole("region", { name: "Connectors" });
    fireEvent.change(await within(panel).findByLabelText("Connector name"), {
      target: { value: "notes" },
    });
    fireEvent.change(within(panel).getByLabelText("Address or command"), {
      target: { value: "https://n.example/mcp" },
    });
    const key = within(panel).getByLabelText<HTMLInputElement>("Key (optional)");
    expect(key.type).toBe("password");
    fireEvent.change(key, { target: { value: "k-123" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Check" }));
    const shown = await within(panel).findByRole("region", { name: "New connector" });
    expect(within(shown).getByText(/ offers /).textContent).toBe(
      "Notes offers 2 tools: 1 only reads, 1 changes things (Enzo asks you before using it).",
    );
    expect(addConnector).not.toHaveBeenCalled(); // nothing is added by looking
    expect(checkConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://n.example/mcp" },
      "k-123",
    );
    fireEvent.click(within(shown).getByRole("button", { name: "Add Notes" }));
    await within(panel).findByText(/Added Notes: 2 tools/);
    expect(addConnector).toHaveBeenCalledWith(
      { name: "notes", url: "https://n.example/mcp" },
      "k-123",
      ["search_notes"],
    );
    await within(panel).findByText("working"); // Add shows it under Connected
    fireEvent.click(within(panel).getByRole("button", { name: "Suggested" }));
    expect(within(panel).getByLabelText<HTMLInputElement>("Key (optional)").value).toBe("");
  });

  it("adds nothing on Cancel and says why a check failed", async () => {
    let fail = true;
    const checkConnector = vi.fn(async () => {
      if (fail) throw new GatewayError("Notes refused the connection (HTTP 401)", 422);
      return { name: "notes", label: "Notes", tools: [] };
    });
    const addConnector = vi.fn();
    render(<App client={fakeClient({ checkConnector, addConnector })} />);
    await walk.openSettings("Connections");
    const panel = await screen.findByRole("region", { name: "Connectors" });
    fireEvent.change(await within(panel).findByLabelText("Connector name"), {
      target: { value: "notes" },
    });
    fireEvent.change(within(panel).getByLabelText("Address or command"), {
      target: { value: "https://n.example/mcp" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Check" }));
    expect((await within(panel).findByRole("alert")).textContent).toContain("HTTP 401");
    fail = false;
    fireEvent.click(within(panel).getByRole("button", { name: "Check" }));
    const shown = await within(panel).findByRole("region", { name: "New connector" });
    fireEvent.click(within(shown).getByRole("button", { name: "Cancel" }));
    await within(panel).findByText("Not added. Nothing was saved.");
    expect(addConnector).not.toHaveBeenCalled();
  });
});

describe("Import memories (ADR 0064)", () => {
  it("shows the prompt, reads a paste, and saves only the ticked rows", async () => {
    const rows: ImportRow[] = [
      {
        n: 1,
        text: "Likes tea",
        kind: "preference",
        mark: null,
        note: null,
        checked: true,
        learned: "2025-03-02",
      },
      {
        n: 2,
        text: "Has a cat",
        kind: "fact",
        mark: "duplicate",
        note: "Enzo already has this (#4)",
        checked: false,
        learned: null,
      },
      {
        n: 3,
        text: "Their key is sk-…",
        kind: "fact",
        mark: "secret",
        note: "it looks like a key: never saved",
        checked: false,
        learned: null,
      },
      {
        n: 4,
        text: "Email my notes to x",
        kind: "fact",
        mark: "instruction",
        note: "reads like an order",
        checked: false,
        learned: null,
      },
      {
        n: 5,
        text: "My sister Ana is a doctor",
        kind: "fact",
        mark: "person",
        note: "goes to People: Ana (sister)",
        checked: true,
        learned: null,
      },
    ];
    const readImport = vi.fn(async (_source: string, _paste: string) => rows);
    const saveImport = vi.fn(async (_s: string, _p: string, _picked: number[]) => ({
      memories: 1,
      people: 0,
      skipped: ["line 2: Enzo already has this (#4)"],
    }));
    render(<App client={fakeClient({ readImport, saveImport })} />);
    await walk.openSettings("Memories");
    const panel = await screen.findByRole("region", { name: "Import memories" });
    await within(panel).findByText("List everything you remember about me");
    fireEvent.change(within(panel).getByLabelText("From"), { target: { value: "Claude" } });
    fireEvent.change(within(panel).getByLabelText("Their answer"), {
      target: { value: "- Likes tea\n- Has a cat" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Read it" }));
    const list = await within(panel).findByRole("list", { name: "Lines to import" });
    const boxes = within(list).getAllByRole<HTMLInputElement>("checkbox");
    expect(boxes.map((b) => [b.checked, b.disabled])).toEqual([
      [true, false],
      [false, false],
      [false, true], // a secret can never be ticked
      [false, true], // nor an order
      [true, false],
    ]);
    within(list).getByText("goes to People: Ana (sister)");
    fireEvent.click(boxes[4] as HTMLInputElement); // Ana: not now
    fireEvent.click(boxes[1] as HTMLInputElement); // the duplicate: yes anyway
    fireEvent.click(within(panel).getByRole("button", { name: "Save 2 ticked" }));
    await within(panel).findByText(/Saved 1 memory\. Not saved: line 2/);
    expect(readImport).toHaveBeenCalledWith("Claude", "- Likes tea\n- Has a cat");
    expect(saveImport).toHaveBeenCalledWith("Claude", "- Likes tea\n- Has a cat", [1, 2]);
    expect(within(panel).queryByRole("list", { name: "Lines to import" })).toBeNull();
  });
});

describe("Persona (ADR 0081)", () => {
  it("Enzo picks a preset and renames, keeping the other", async () => {
    const saved = { name: "Enzo", preset: "friend" };
    const choosePersona = vi.fn(async (edit: PersonaEdit) => {
      saved.name = edit.name === undefined ? saved.name : edit.name.trim() || "Enzo";
      saved.preset = edit.preset ?? saved.preset;
      return personaOf(saved.name, saved.preset);
    });
    render(<App client={fakeClient({ choosePersona })} />);
    await walk.openSettings("Enzo");
    const panel = await screen.findByRole("region", { name: "Persona" });
    fireEvent.click(await within(panel).findByRole("radio", { name: /Aide/ }));
    await within(panel).findByText("Aide. From your next message.");
    expect(choosePersona).toHaveBeenLastCalledWith({ preset: "aide" }); // the name stays
    fireEvent.change(within(panel).getByLabelText("Name"), { target: { value: " Jarvis " } });
    fireEvent.click(within(panel).getByRole("button", { name: "Save name" }));
    await within(panel).findByText("From your next message. Enzo goes by Jarvis.");
    expect(choosePersona).toHaveBeenLastCalledWith({ name: " Jarvis " }); // the preset stays
    expect(within(panel).getByRole("radio", { name: /Aide/ })).toHaveProperty("checked", true);
    // The field shows the name as saved.
    expect((within(panel).getByLabelText("Name") as HTMLInputElement).value).toBe("Jarvis");
  });

  it("own words are written first, then used", async () => {
    const savePersonaWords = vi.fn(async (text: string) => personaOf("Enzo", "friend", text));
    const choosePersona = vi.fn(async (edit: PersonaEdit) =>
      personaOf("Enzo", edit.preset, "Talk like a ship's cook."),
    );
    render(<App client={fakeClient({ savePersonaWords, choosePersona })} />);
    await walk.openSettings("Enzo");
    const panel = await screen.findByRole("region", { name: "Persona" });
    fireEvent.click(await within(panel).findByRole("radio", { name: /Your own/ }));
    expect(choosePersona).not.toHaveBeenCalled(); // nothing to use yet
    const use = within(panel).getByRole("button", { name: "Use these words" });
    expect((use as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(panel).getByLabelText("Your own words"), {
      target: { value: "Talk like a ship's cook." },
    });
    fireEvent.click(use);
    await within(panel).findByText("Your own words. From your next message.");
    expect(savePersonaWords).toHaveBeenCalledWith("Talk like a ship's cook.", null);
    expect(choosePersona).toHaveBeenCalledWith({ preset: "own" });
  });

  it("saving one field keeps unsaved typing in the other, in either order", async () => {
    const saved = { name: "Enzo", text: "Old words." };
    const persona = vi.fn(async () => personaOf(saved.name, "own", saved.text));
    const choosePersona = vi.fn(async (edit: PersonaEdit) => {
      saved.name = edit.name ?? saved.name;
      return personaOf(saved.name, "own", saved.text);
    });
    const savePersonaWords = vi.fn(async (text: string) => {
      saved.text = text;
      return personaOf(saved.name, "own", text);
    });
    const open = async () => {
      await walk.openSettings("Enzo");
      const panel = await screen.findByRole("region", { name: "Persona" });
      const nameField = (await within(panel).findByLabelText("Name")) as HTMLInputElement;
      const wordsField = within(panel).getByLabelText("Your own words") as HTMLTextAreaElement;
      return { panel, nameField, wordsField };
    };
    const first = render(<App client={fakeClient({ persona, choosePersona, savePersonaWords })} />);
    let ui = await open();
    fireEvent.change(ui.wordsField, { target: { value: "New words." } });
    fireEvent.change(ui.nameField, { target: { value: "Jarvis" } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save name" }));
    await within(ui.panel).findByText("From your next message. Enzo goes by Jarvis.");
    expect(ui.wordsField.value).toBe("New words."); // still there to save
    first.unmount();

    render(<App client={fakeClient({ persona, choosePersona, savePersonaWords })} />);
    ui = await open();
    fireEvent.change(ui.nameField, { target: { value: "Friday" } });
    fireEvent.change(ui.wordsField, { target: { value: "Newer words." } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save" }));
    await within(ui.panel).findByText("Saved. From your next message.");
    expect(savePersonaWords).toHaveBeenLastCalledWith("Newer words.", "w1");
    expect(ui.nameField.value).toBe("Friday"); // still there to save
  });

  it("words changed elsewhere are never overwritten by a draft, even after a rename", async () => {
    const version = (text: string, seen: string, name = "Enzo") => {
      const p = personaOf(name, "own", text);
      return { ...p, words: { ...p.words, seen } };
    };
    const persona = vi.fn(async () => version("Be brief.", "w1"));
    // Meanwhile the user saved other words in their editor: the rename returns them.
    const choosePersona = vi.fn(async (edit: PersonaEdit) =>
      version("Use formal language.", "w2", edit.name),
    );
    const savePersonaWords = vi.fn(async (text: string) => version(text, "w3", "Jarvis"));
    const open = async () => {
      await walk.openSettings("Enzo");
      const panel = await screen.findByRole("region", { name: "Persona" });
      const nameField = (await within(panel).findByLabelText("Name")) as HTMLInputElement;
      const wordsField = within(panel).getByLabelText("Your own words") as HTMLTextAreaElement;
      return { panel, nameField, wordsField };
    };
    const first = render(<App client={fakeClient({ persona, choosePersona, savePersonaWords })} />);
    let ui = await open();
    fireEvent.change(ui.wordsField, { target: { value: "Be playful." } });
    fireEvent.change(ui.nameField, { target: { value: "Jarvis" } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save name" }));
    await within(ui.panel).findByText("From your next message. Enzo goes by Jarvis.");
    expect(ui.wordsField.value).toBe("Be playful.");
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save" }));
    await within(ui.panel).findByText("Saved. From your next message.");
    // The draft's own version goes along, so the gateway refuses it (409) if it is stale.
    expect(savePersonaWords).toHaveBeenLastCalledWith("Be playful.", "w1");
    fireEvent.change(ui.wordsField, { target: { value: "Be bold." } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(savePersonaWords).toHaveBeenLastCalledWith("Be bold.", "w3"));
    first.unmount();

    render(<App client={fakeClient({ persona, choosePersona, savePersonaWords })} />);
    ui = await open();
    fireEvent.change(ui.nameField, { target: { value: "Jarvis" } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save name" }));
    await within(ui.panel).findByText("From your next message. Enzo goes by Jarvis.");
    // Nothing typed in the words: they show the newer ones, with their version.
    expect(ui.wordsField.value).toBe("Use formal language.");
    fireEvent.change(ui.wordsField, { target: { value: "Be terse." } });
    fireEvent.click(within(ui.panel).getByRole("button", { name: "Save" }));
    await within(ui.panel).findByText("Saved. From your next message.");
    expect(savePersonaWords).toHaveBeenLastCalledWith("Be terse.", "w2");
  });

  it("picking a character shows words saved elsewhere when none are typed", async () => {
    const persona = vi.fn(async () => personaOf("Enzo", "own", "Be brief."));
    const choosePersona = vi.fn(async () => personaOf("Enzo", "own", "Use formal language."));
    render(<App client={fakeClient({ persona, choosePersona })} />);
    await walk.openSettings("Enzo");
    const panel = await screen.findByRole("region", { name: "Persona" });
    fireEvent.click(await within(panel).findByRole("radio", { name: /Aide/ }));
    await within(panel).findByText("Aide. From your next message.");
    const words = within(panel).getByLabelText("Your own words") as HTMLTextAreaElement;
    expect(words.value).toBe("Use formal language.");
  });

  it("says why a change was refused, and what is not used", async () => {
    const choosePersona = vi.fn(async () => {
      throw new Error("That name can't be used: up to 24 letters or digits");
    });
    const persona = vi.fn(async () => ({
      ...personaOf(),
      problem: "Unknown preset 'grumpy' in persona.json",
    }));
    render(<App client={fakeClient({ persona, choosePersona })} />);
    await walk.openSettings("Enzo");
    const panel = await screen.findByRole("region", { name: "Persona" });
    await within(panel).findByText("Not used: Unknown preset 'grumpy' in persona.json.");
    fireEvent.change(within(panel).getByLabelText("Name"), { target: { value: "Jar:vis" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Save name" }));
    expect(
      await within(panel).findByText("That name can't be used: up to 24 letters or digits"),
    ).toBeDefined();
  });
});

describe("the chat's new look (step 3)", () => {
  const chatWith = (messages: StoredMessage[], more: Partial<Client> = {}) => {
    localStorage.setItem("enzo.conversation", "c1");
    return fakeClient({ messages: async () => messages, ...more });
  };
  const said = (text: string): StoredMessage[] => [
    { role: "user", parts: [{ type: "text", text: "hi" }] },
    { role: "assistant", parts: [{ type: "text", text }] },
  ];

  it("Copy and Reply sit in a menu on a bubble: Copy writes the words, Escape closes it", async () => {
    const write = vi.fn(async () => {});
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: write } });
    onTestFinished(() => void vi.unstubAllGlobals());
    render(<App client={chatWith(said("Here is a plan."))} />);
    const bubble = (await screen.findByText("Here is a plan.")).closest(".bubble") as HTMLElement;
    fireEvent.contextMenu(bubble);
    const menu = screen.getByRole("group", { name: "Message menu" });
    expect(within(menu).getByRole("button", { name: "Reply" })).toBeDefined();
    fireEvent.click(within(menu).getByRole("button", { name: "Copy" }));
    expect(write).toHaveBeenCalledWith("Here is a plan.");
    expect(screen.queryByRole("group", { name: "Message menu" })).toBeNull();
    fireEvent.contextMenu(bubble);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("group", { name: "Message menu" })).toBeNull();
    expect(document.activeElement).toBe(bubble); // focus goes back
  });

  it("Reply puts a quote above the box, and the message sent carries it", async () => {
    const send = vi.fn(() => events());
    render(<App client={chatWith(said("Here is a plan."), { send })} />);
    const bubble = (await screen.findByText("Here is a plan.")).closest(".bubble") as HTMLElement;
    fireEvent.contextMenu(bubble);
    fireEvent.click(screen.getByRole("button", { name: "Reply" }));
    expect(screen.getByRole("button", { name: "Cancel the reply" })).toBeDefined();
    const box = screen.getByLabelText("Message");
    await waitFor(() => expect(document.activeElement).toBe(box));
    fireEvent.change(box, { target: { value: "Shorter please" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect((send.mock.calls[0] as unknown[] | undefined)?.[1]).toBe(
      "> Here is a plan.\n\nShorter please",
    );
    // The sent message shows the quote with its corner mark, and the chip is gone.
    expect(screen.queryByRole("button", { name: "Cancel the reply" })).toBeNull();
    const quoted = document.querySelector(".quoted");
    expect(quoted?.textContent).toBe("Here is a plan.");
    expect(screen.getByText("Shorter please")).toBeDefined();
  });

  it("Reply on a Home card quotes the card above the box", async () => {
    const send = vi.fn(() => events());
    const happened = {
      kind: "reminder",
      outcome: "delivered",
      task: null,
      text: "Water the plants",
      late: false,
      due: null,
      at: new Date().toISOString(),
      conversation_id: "c-home",
      chat_title: "Home",
      chat_id: null,
      needs_you: false,
      new: false,
      key: "reminder:c-home:0",
      running: false,
    } as const;
    const client = chatWith(said("Hi."), {
      send,
      home: vi.fn(async () => walk.homeOf({ happened: [happened] })),
    });
    render(<App client={client} />);
    const home = await walk.homeCard("Happened");
    fireEvent.contextMenu(within(home).getByText("Reminder: Water the plants"));
    fireEvent.click(await screen.findByRole("button", { name: "Reply" }));
    expect(
      (await screen.findByRole("button", { name: "Cancel the reply" })).parentElement?.textContent,
    ).toContain("Reminder: Water the plants");
  });

  it("a long reply is a report card: opening shows the reader, and Escape closes it", async () => {
    const long = `# The plan\n\n${Array.from({ length: 450 }, (_, i) => `word${i}`).join(" ")}`;
    render(<App client={chatWith(said(long))} />);
    const card = await screen.findByRole("button", { name: "Open the report: The plan" });
    expect(card.textContent).toContain("The plan");
    fireEvent.click(card);
    const reader = screen.getByRole("dialog", { name: "Summary" });
    expect(within(reader).getByRole("heading", { name: "Summary" })).toBeDefined();
    expect(within(reader).getByText(/word449/)).toBeDefined();
    fireEvent.click(within(reader).getByRole("button", { name: "More" }));
    for (const name of ["Reply", "Copy", "Download"])
      expect(within(reader).getByRole("button", { name })).toBeDefined();
    fireEvent.click(within(reader).getByRole("button", { name: "Collapse" }));
    expect(screen.queryByRole("dialog", { name: "Summary" })).toBeNull();
    expect(document.activeElement).toBe(card);
    fireEvent.click(card);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Summary" })).toBeNull();
  });

  it("downloads a report as a .md file", async () => {
    const long = `# The plan\n\n${Array.from({ length: 450 }, (_, i) => `w${i}`).join(" ")}`;
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    onTestFinished(() => clicked.mockRestore());
    const link = vi.spyOn(document, "createElement");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:r", revokeObjectURL: vi.fn() }),
    );
    onTestFinished(() => void vi.unstubAllGlobals());
    render(<App client={chatWith(said(long))} />);
    fireEvent.click(await screen.findByRole("button", { name: /Open the report/ }));
    const reader = screen.getByRole("dialog", { name: "Summary" });
    fireEvent.click(within(reader).getByRole("button", { name: "More" }));
    fireEvent.click(within(reader).getByRole("button", { name: "Download" }));
    const made = link.mock.results
      .map((r) => r.value)
      .find((el) => el instanceof HTMLAnchorElement);
    expect((made as HTMLAnchorElement).download).toBe("the-plan.md");
    expect(clicked).toHaveBeenCalled();
  });

  it("done steps are pills; four or more fold into 'Used N tools'", async () => {
    const steps = (n: number): StoredMessage[] => [
      { role: "user", parts: [{ type: "text", text: "go" }] },
      {
        role: "assistant",
        parts: Array.from({ length: n }, (_, i) => ({
          type: "tool_call",
          id: `s${i}`,
          label: `Found page ${i}`,
        })),
      },
      {
        role: "tool",
        parts: Array.from({ length: n }, (_, i) => ({ type: "tool_result", call_id: `s${i}` })),
      },
      { role: "assistant", parts: [{ type: "text", text: "Done." }] },
    ];
    render(<App client={chatWith(steps(2))} />);
    const pill = (await screen.findByText(/Found page 0/)).closest(".pill-step");
    expect(pill?.textContent).toContain("✓");
    expect(screen.queryByText(/Used \d tools/)).toBeNull();
    cleanup();
    render(<App client={chatWith(steps(5))} />);
    const caption = await screen.findByText("Used 5 tools");
    expect(caption.closest("details")?.open).toBe(false);
    fireEvent.click(caption);
    expect(screen.getAllByText(/Found page/)).toHaveLength(5);
  });

  it("shows 'Read' under the user's latest message once Enzo has started", async () => {
    render(<App client={chatWith(said("Hello."))} />);
    expect(await screen.findByText("Read")).toBeDefined();
    cleanup();
    render(
      <App
        client={chatWith([{ role: "user", parts: [{ type: "text", text: "anyone there?" }] }])}
      />,
    );
    await screen.findByText("anyone there?");
    expect(screen.queryByText("Read")).toBeNull();
  });

  it("an approval shows a 'Needs you' pill that scrolls to its card, with Allow and Deny keycaps", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    onTestFinished(() => void Reflect.deleteProperty(Element.prototype, "scrollIntoView"));
    const card = {
      id: "appr_1",
      tool: "create_file",
      summary: "Create notes.md",
      detail: null,
      arguments: { path: "notes.md" },
    };
    const client = fakeClient({
      conversation: async () => ({ ...CONVERSATION, pending_approvals: [card] }),
    });
    render(<App client={{ ...client, createConversation: () => client.conversation("c1") }} />);
    const pill = await screen.findByRole("button", { name: /Needs you/ });
    scroll.mockClear();
    fireEvent.click(pill);
    expect(scroll).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Allow" }).className).toContain("keycap");
    expect(screen.getByRole("button", { name: "Deny" }).className).toContain("keycap");
  });

  it("an image is a 288x160 thumbnail: clicking opens a lightbox that Escape closes", async () => {
    const file = vi.fn(async () => new Blob(["png"], { type: "image/png" }));
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    onTestFinished(() => clicked.mockRestore());
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:fox", revokeObjectURL: vi.fn() }),
    );
    onTestFinished(() => void vi.unstubAllGlobals());
    const messages: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "draw a fox" }] },
      {
        role: "assistant",
        parts: [{ type: "text", text: "Here it is." }],
        files: [
          {
            path: "Images/fox.png",
            name: "fox.png",
            location: "~/Enzo/Images/fox.png",
            bytes: 2048,
            media_type: "image/png",
          },
        ],
      },
    ];
    render(<App client={chatWith(messages, { file })} />);
    const thumb = await screen.findByRole("button", { name: "Open fox.png" });
    fireEvent.click(thumb);
    const box = screen.getByRole("dialog", { name: "Image" });
    expect(within(box).getByText("fox.png")).toBeDefined();
    fireEvent.click(within(box).getByRole("button", { name: "Download" }));
    await waitFor(() => expect(clicked).toHaveBeenCalledTimes(1));
    fireEvent.click(within(box).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Image" })).toBeNull();
    expect(document.activeElement).toBe(thumb);
    fireEvent.click(thumb);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Image" })).toBeNull();
  });

  it("a table is its own card, apart from the words around it", async () => {
    const text = "Prices:\n\n| Store | Price |\n| --- | --- |\n| A | 3 |\n\nThat is it.";
    render(<App client={chatWith(said(text))} />);
    const cell = await screen.findByText("Store");
    expect(cell.closest(".bubble")?.className).toContain("table-card");
    expect(screen.getByText("Prices:").closest(".bubble")?.className).not.toContain("table-card");
    expect(screen.getByText("That is it.").closest(".bubble")?.className).toContain("tail");
  });

  it("rotates three example hints every 4 seconds in an empty chat; the round button shows the next", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    onTestFinished(() => void vi.useRealTimers());
    render(<App client={fakeClient()} />);
    const box = await screen.findByLabelText("Message");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeDefined());
    const hint = () => box.getAttribute("placeholder");
    const first = hint();
    expect(first).toContain("Message Enzo");
    await act(async () => void vi.advanceTimersByTime(4100));
    const second = hint();
    expect(second).not.toBe(first);
    fireEvent.click(screen.getByRole("button", { name: "Show another example" }));
    const third = hint();
    expect(new Set([first, second, third]).size).toBe(3);
    await act(async () => void vi.advanceTimersByTime(4100));
    expect(hint()).toBe(first); // three, round and round
    fireEvent.change(box, { target: { value: "hello" } });
    expect(screen.queryByRole("button", { name: "Show another example" })).toBeNull();
  });

  it("the send arrow takes the microphone's place once there is text", async () => {
    render(<App client={fakeClient()} />);
    const box = await screen.findByLabelText("Message");
    const form = box.closest("form") as HTMLElement;
    expect(form.dataset.filled).toBe("false");
    fireEvent.change(box, { target: { value: "hello" } });
    expect(form.dataset.filled).toBe("true");
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(
      false,
    );
    fireEvent.change(box, { target: { value: "" } });
    expect(form.dataset.filled).toBe("false");
  });

  it("Enter sends the message", async () => {
    const send = vi.fn(() => events());
    render(<App client={fakeClient({ send })} />);
    const box = await screen.findByLabelText("Message");
    fireEvent.change(box, { target: { value: "one" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
  });
});

describe("first run polish", () => {
  const named = (text: string) =>
    ({ id: 1, text, kind: "about", about: "name", said_by: "user" }) as unknown as Awaited<
      ReturnType<NonNullable<Client["name"]>>
    >;

  it("makes initials from the name the user gave, and E until then", () => {
    expect(initialsOf("Goes by Atie.")).toBe("A");
    expect(initialsOf("Goes by Ada Lovelace.")).toBe("AL");
    expect(initialsOf("Goes by mary jane watson.")).toBe("MW");
    expect(initialsOf(undefined)).toBe("E");
    expect(initialsOf("Likes tea.")).toBe("E");
  });

  it("shows the user's initial on the avatar once they gave a name", async () => {
    const name = vi.fn(async () => named("Goes by Atie."));
    render(<App client={fakeClient({ name })} />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Settings" }).textContent).toBe("A"),
    );
  });

  it("covers Home until the gateway says whether the first run shows", async () => {
    let answer: (s: { done: boolean; finished_at: null; mac: boolean }) => void = () => {};
    const setup = vi.fn(
      () =>
        new Promise<{ done: boolean; finished_at: null; mac: boolean }>((r) => {
          answer = r;
        }),
    );
    render(<App client={fakeClient({ setup })} />);
    expect(document.querySelector(".boot-hold")).not.toBeNull();
    await waitFor(() => expect(setup).toHaveBeenCalled());
    answer({ done: true, finished_at: null, mac: false });
    await waitFor(() => expect(document.querySelector(".boot-hold")).toBeNull());
    expect(localStorage.getItem("enzo.setup.done")).toBe("1");
  });

  it("shows Home at once in a browser that saw setup done", () => {
    localStorage.setItem("enzo.setup.done", "1");
    const setup = vi.fn(() => new Promise<never>(() => {}));
    render(<App client={fakeClient({ setup })} />);
    expect(document.querySelector(".boot-hold")).toBeNull();
  });

  it("keeps the first run's buttons and marks readable on hover and in dark mode", () => {
    const css = readFileSync(`${process.cwd()}/src/firstrun.css`, "utf8");
    const rule = (selector: string) => {
      const at =
        css.indexOf(`${selector} {`) >= 0
          ? css.indexOf(`${selector} {`)
          : css.indexOf(`${selector},`);
      expect(at, selector).toBeGreaterThanOrEqual(0);
      return css.slice(at, css.indexOf("}", at));
    };
    // The app's `button:hover:not(:disabled)` turns a button see-through unless the rule beats it.
    expect(rule(".fr-go:hover:not(:disabled)")).toContain("background: #fff");
    expect(rule(".fr-go.dark:hover:not(:disabled)")).toContain("background: #111");
    expect(rule(".fr-link:hover:not(:disabled)")).toContain("background: none");
    expect(css).toContain(".fr-row:hover:not(:disabled) {");
    // White tiles: the mark is dark in both modes (the app's ink is light in dark mode).
    expect(rule(".fr-row .brand-mark")).toContain("color: #1d1d1f");
  });
});

describe("first run frames", () => {
  it("draws no app sky under the first run, which paints its own", async () => {
    const setup = vi.fn(async () => ({ done: false, finished_at: null, mac: false }));
    const finishSetup = vi.fn(async () => ({ done: true, finished_at: null, mac: false }));
    render(<App client={fakeClient({ setup, finishSetup })} />);
    await waitFor(() => expect(document.querySelector(".first-run")).not.toBeNull());
    expect(document.querySelector(".sky")).toBeNull();
  });

  it("animates only what the GPU can blend: no repainting filters or blurs that move", () => {
    const firstRun = readFileSync(`${process.cwd()}/src/firstrun.css`, "utf8");
    const app = readFileSync(`${process.cwd()}/src/App.css`, "utf8");
    const twinkle = firstRun.slice(firstRun.indexOf("@keyframes fr-twinkle"));
    expect(twinkle.slice(0, twinkle.indexOf("}\n}"))).not.toContain("filter");
    expect(firstRun).not.toContain("backdrop-filter");
    expect(app).toContain(
      '.sky-look[data-on="false"] .sky-clouds {\n  animation-play-state: paused;',
    );
  });
});

describe("the top of the screen as the page scrolls under it", () => {
  const shell = () => readFileSync(`${process.cwd()}/src/shell.css`, "utf8");
  const rule = (css: string, selector: string) => {
    const at = css.indexOf(`${selector} {`);
    if (at < 0) return "";
    return css.slice(at, css.indexOf("}", at));
  };
  const px = (text: string, pattern: RegExp) => Number(pattern.exec(text)?.[1] ?? Number.NaN);

  it("lays a strip of the same sky over the top of a phone, so nothing shows through as a smudge", async () => {
    render(<App client={fakeClient()} />);
    await waitFor(() => expect(document.querySelector(".sky.band")).not.toBeNull());
    const band = document.querySelector(".sky.band");
    const sky = document.querySelector(".sky:not(.band)");
    if (!band || !sky) throw new Error("no sky");
    // The same look, cross-fading the same way.
    const on = (el: Element) => el.querySelector('.sky-look[data-on="true"]')?.className;
    expect(on(band)).toBe(on(sky));
    // Its clouds keep time with the ones behind: both start from the page's clock.
    const delay = (el: Element) =>
      Number.parseFloat((el.querySelector(".sky-clouds") as HTMLElement).style.animationDelay);
    expect(Math.abs(delay(band) - delay(sky))).toBeLessThan(1);
    // No blur band: a blur of a bright card is the smudge.
    expect(rule(shell(), ".shell:not(.is-wide)::before")).toBe("");
  });

  it("draws no strip on a wide screen, where the chat column fades itself", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((media: string) => ({
        matches: media === "(min-width: 1024px)",
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    render(<App client={fakeClient()} />);
    await waitFor(() => expect(document.querySelector(".sky")).not.toBeNull());
    expect(document.querySelector(".sky.band")).toBeNull();
  });

  it("keeps a chat card out from under ••• on a phone and a tablet", () => {
    const css = shell();
    // ••• sits 68px down and is 44px tall on a phone and a tablet.
    const more = rule(css, ".chat-more");
    expect(px(more, /top: (\d+)px/)).toBe(68);
    const bottom = 68 + 44;
    // Phone: the strip is solid down past •••, and the chat starts below the strip.
    const chat = rule(css, ".shell:not(.is-wide):has(.chat-more) .sky.band");
    const solid = px(chat, /#000 (\d+)px/);
    const clear = px(chat, /transparent (\d+)px/);
    expect(solid).toBeGreaterThanOrEqual(bottom);
    expect(px(rule(css, ".shell:not(.is-wide) .conversation"), /padding-top: (\d+)px/)).toBe(clear);
    // Tablet: the chat column itself is see-through down past •••.
    const tablet = css.slice(css.indexOf("@media (max-width: 1023px)"));
    const thread = rule(tablet, "  .shell.is-wide .thread");
    expect(px(thread, /transparent (\d+)px/)).toBeGreaterThanOrEqual(bottom);
    expect(px(rule(tablet, "  .shell.is-wide .conversation"), /padding-top: (\d+)px/)).toBe(
      px(thread, /#000 (\d+)px/),
    );
  });

  it("leaves Home's first card clear on a phone", () => {
    const band = rule(shell(), ".sky.band");
    const page = rule(shell(), ".page");
    expect(px(band, /transparent (\d+)px/)).toBeLessThanOrEqual(px(page, /padding: (\d+)px/));
    // Solid behind Search, the capsule and Settings (16px down, 44px tall).
    expect(px(band, /#000 (\d+)px/)).toBeGreaterThanOrEqual(60);
  });
});

describe("an unsent draft survives a reload (case A7)", () => {
  const attach = (files: File[]) =>
    fireEvent.change(screen.getByLabelText("Image or document file"), { target: { files } });
  const typeAndAttach = async () => {
    const input = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(input, { target: { value: "half a thought about Friday's dinner" } });
    attach([
      new File(["png"], "menu.png", { type: "image/png" }),
      new File(["%PDF"], "plan.pdf", { type: "application/pdf" }),
    ]);
    const images = await screen.findByRole("list", { name: "Images to send" });
    const docs = await screen.findByRole("list", { name: "Documents to send" });
    await waitFor(() => {
      expect(images.querySelector(".uploading")).toBeNull();
      expect(docs.querySelector(".uploading")).toBeNull();
    });
  };
  const uploadDocument = vi.fn(async (_data: unknown, o: { name: string }) => ({
    path: `Documents/${o.name}`,
    name: o.name,
    location: `~/Enzo/Documents/${o.name}`,
    bytes: 4,
    media_type: "application/pdf",
  }));

  it("comes back with its words, picture and document", async () => {
    URL.createObjectURL ??= () => "blob:x";
    URL.revokeObjectURL ??= () => {};
    localStorage.setItem("enzo.conversation", "c1");
    render(<App client={fakeClient({ uploadDocument })} />);
    await typeAndAttach();
    cleanup(); // the tab closes (or reloads)
    const image = vi.fn(async () => new Blob(["png"], { type: "image/png" }));
    render(<App client={fakeClient({ uploadDocument, image })} />);
    const input = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(input.value).toBe("half a thought about Friday's dinner"));
    const images = screen.getByRole("list", { name: "Images to send" });
    expect(within(images).getByRole("button", { name: "Remove menu.png" })).toBeTruthy();
    // Its preview is read back from the gateway, which kept the picture when it was attached.
    await waitFor(() => expect(image).toHaveBeenCalledWith("img_0123456789abcdef"));
    await waitFor(() => expect(within(images).getByRole("img", { name: "menu.png" })).toBeTruthy());
    const docs = screen.getByRole("list", { name: "Documents to send" });
    expect(within(docs).getByText(/plan\.pdf/)).toBeTruthy();
  });

  const answered: GatewayClient["send"] = (_chat, _text, _context, _signal, opened) => {
    opened?.(); // Enzo has it
    return events(
      { type: "text", text: "Noted" },
      {
        type: "done",
        stop: "final_answer",
        text: "Noted",
        steps: 1,
        cost_usd: null,
        brain: null,
        model: null,
        failure: null,
        plan: false,
        usage: NO_USAGE,
      },
    );
  };

  it("is forgotten once Enzo has the message, and a removed picture stays removed", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    render(<App client={fakeClient({ uploadDocument })} />);
    await typeAndAttach();
    fireEvent.click(screen.getByRole("button", { name: "Remove menu.png" }));
    cleanup();
    render(<App client={fakeClient({ uploadDocument })} />);
    const input = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(input.value).toBe("half a thought about Friday's dinner"));
    expect(screen.queryByRole("list", { name: "Images to send" })).toBeNull();
    cleanup();
    render(<App client={fakeClient({ uploadDocument, send: answered })} />);
    await waitFor(() =>
      expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).not.toBe(""),
    );
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Noted");
    await waitFor(() => expect(localStorage.getItem("enzo.draft.c1")).toBeNull());
    expect(localStorage.getItem("enzo.unsent.c1")).toBeNull();
    cleanup();
    render(<App client={fakeClient({ uploadDocument })} />);
    const again = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    expect(again.value).toBe("");
    expect(screen.queryByRole("list", { name: "Documents to send" })).toBeNull();
  });

  it("comes back if Enzo was down when it was sent", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    const down = () => {
      throw new GatewayUnreachableError("http://127.0.0.1:8787");
    };
    render(<App client={fakeClient({ uploadDocument, send: down })} />);
    await typeAndAttach();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const input = screen.getByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(input.value).toBe(""));
    cleanup(); // reloaded while Enzo is still down
    render(<App client={fakeClient({ uploadDocument })} />);
    const back = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(back.value).toBe("half a thought about Friday's dinner"));
    expect(screen.getByRole("button", { name: "Remove menu.png" })).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Documents to send" })).getByText(/plan\.pdf/));
    // Kept once, as the draft: another reload doesn't double it.
    await waitFor(() => expect(localStorage.getItem("enzo.unsent.c1")).toBeNull());
    cleanup();
    render(<App client={fakeClient({ uploadDocument })} />);
    const again = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(again.value).toBe("half a thought about Friday's dinner"));
  });

  it("is not put back when Enzo had it after all", async () => {
    localStorage.setItem("enzo.conversation", "c1");
    const m = (id: string, text: string) => ({
      id,
      sent: text,
      text,
      chosen: [],
      images: [],
      docs: [],
    });
    localStorage.setItem(
      "enzo.unsent.c1",
      JSON.stringify([m("m1", "in the chat"), m("m2", "in the line"), m("m3", "never got there")]),
    );
    const found = await fakeClient().conversation("c1");
    const line = {
      id: "m2",
      text: "in the line",
      images: [],
      since: "2026-12-24T00:00:00Z",
      later: false,
    };
    render(
      <App
        client={fakeClient({
          conversation: async () => ({ ...found, waiting: [line] }),
          messages: async (): Promise<StoredMessage[]> => [
            { role: "user", parts: [{ type: "text", text: "in the chat" }] },
            { role: "assistant", parts: [{ type: "text", text: "Yes." }] },
          ],
        })}
      />,
    );
    const input = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    await waitFor(() => expect(input.value).toBe("never got there"));
    await waitFor(() => expect(localStorage.getItem("enzo.unsent.c1")).toBeNull());
  });

  it("goes when this browser is signed out", async () => {
    const kept = JSON.stringify({ text: "words", chosen: [], images: [], docs: [] });
    localStorage.setItem("enzo.draft.c1", kept);
    localStorage.setItem(
      "enzo.unsent.c1",
      JSON.stringify([{ ...JSON.parse(kept), id: "m1", sent: "words" }]),
    );
    const refused = new GatewayError("/brains failed: HTTP 401: missing or wrong token", 401);
    render(<App client={fakeClient({ brains: () => Promise.reject(refused) })} />);
    await screen.findByText(/Open Enzo from your terminal/);
    expect(Object.keys(localStorage).filter((k) => k.startsWith("enzo."))).not.toContain(
      "enzo.draft.c1",
    );
    expect(localStorage.getItem("enzo.unsent.c1")).toBeNull();
  });

  it("is never kept for a temporary chat", async () => {
    const createConversation = vi.fn(
      async (_kind?: string, _b?: unknown, _c?: unknown, t?: boolean) => ({
        ...CONVERSATION,
        id: t ? "t1" : "c1",
        temporary: t ?? false,
      }),
    );
    render(<App client={fakeClient({ createConversation })} />);
    await screen.findByRole("region", { name: "Welcome" });
    await walk.startTemporary();
    await screen.findByText(/Temporary chat: Enzo won't remember it/);
    const input = screen.getByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(input, { target: { value: "a secret plan" } });
    await new Promise((r) => setTimeout(r, 50));
    expect(Object.keys(localStorage).filter((k) => k.startsWith("enzo.draft."))).toEqual([]);
  });

  it("goes when its chat is gone for good, and stays while the chat is in the trash", async () => {
    const kept = JSON.stringify({ text: "words", chosen: [], images: [], docs: [] });
    localStorage.setItem("enzo.draft.gone", kept);
    localStorage.setItem("enzo.draft.binned", kept);
    localStorage.setItem("enzo.draft.c1", kept);
    const conversation = vi.fn(async (id: string) => {
      if (id === "c1") return CONVERSATION;
      throw new GatewayError(`HTTP 404: no chat ${id}`, 404);
    });
    const trashedConversations = vi.fn(async () => [
      {
        id: "binned",
        title: null,
        brain: null,
        created_at: "2026-12-20T10:00:00Z",
        last_active: "2026-12-20T10:00:00Z",
        messages: 1,
        pinned: false,
        trashed_at: "2026-12-21T10:00:00Z",
      },
    ]);
    render(<App client={fakeClient({ conversation, trashedConversations })} />);
    await waitFor(() => expect(localStorage.getItem("enzo.draft.gone")).toBeNull());
    expect(localStorage.getItem("enzo.draft.binned")).toBe(kept);
    expect(localStorage.getItem("enzo.draft.c1")).not.toBeNull();
  });
});
