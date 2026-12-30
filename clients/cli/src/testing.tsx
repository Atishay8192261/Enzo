/** Helpers for the terminal app's tests: a fake gateway, and driving the screen like a user. */
import { mock } from "bun:test";
import type {
  AboutClient,
  AccountsClient,
  ApprovalsClient,
  ChatClient,
  ChatsClient,
  ConnectorsClient,
  ConnectorToolsClient,
  ContextClient,
  ConversationMemory,
  FeedClient,
  GoalsClient,
  HelpersClient,
  IdeasClient,
  ImagesClient,
  ImportClient,
  LibraryClient,
  LoginsClient,
  MediaClient,
  MemoryClient,
  PeopleClient,
  PersonaClient,
  PlaybooksClient,
  PrivacyClient,
  ProjectsClient,
  QuietClient,
  ScheduleClient,
  SetupClient,
  SpendingClient,
  Start,
  StoredImagesClient,
  TrashClient,
  WorkflowsClient,
} from "@enzo/chat";
import type {
  AgentEvent,
  Brain,
  Connector,
  ConnectorPreview,
  ConnectorSpec,
  ContextUse,
  Conversation,
  ConversationUsage,
  FoundFile,
  GatewayEvent,
  Helper,
  Idea,
  ImportRow,
  MediaOverview,
  Persona,
  PersonaEdit,
  PersonaPreset,
  ProviderConnection,
  Spend,
  Usage,
  WorkflowRun,
  WorkflowStep,
} from "@enzo/sdk";
import type { TerminalCapabilities } from "@opentui/core";
import { testRender } from "@opentui/react/test-utils";
import type React from "react";
import { act } from "react";
import { App } from "./App.tsx";
import type { Restart } from "./memory.ts";
import type { UpdateClient } from "./update.ts";

export const BRAINS: Brain[] = [
  {
    name: "claude-sonnet",
    provider: "anthropic",
    model: "claude-sonnet-5-5",
    priced: true,
    tier: "balanced",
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

export const MEDIA: MediaOverview = {
  spent_today_usd: 0.053,
  limit_usd: 2,
  limit_chosen: false,
  made_today: 1,
  unknown_costs_today: 0,
  makers: [
    {
      name: "openai-image",
      kind: "image",
      provider: "openai",
      account: "OpenAI",
      model: "gpt-image-2",
      recommended: true,
      available: true,
      connected: true,
      note: null,
      price: "$0.053 an image (medium quality, square)",
    },
    {
      name: "openai-video",
      kind: "video",
      provider: "openai",
      account: "OpenAI",
      model: "sora-2",
      recommended: false,
      available: false,
      connected: true,
      note: "shut down",
      price: null,
    },
  ],
  recent: [
    {
      kind: "image",
      account: "OpenAI",
      model: "gpt-image-2",
      prompt: "a fox",
      started_at: "2026-12-01T10:00:00Z",
      outcome: "made",
      cost_usd: 0.053,
      estimated_usd: 0.053,
      path: "Images/fox.png",
      error: null,
    },
  ],
};

export const CONVERSATION: Conversation = { id: "c1", kind: "main", title: null, brain: null };

export const CONNECTIONS: ProviderConnection[] = [
  {
    provider: "anthropic",
    connected: true,
    method: "api_key",
    connected_at: "2026-11-17T20:00:00Z",
    methods: ["api_key"],
    models: ["claude-opus-5-5"],
    tools: [],
    purpose: null,
    label: null,
  },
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

export const NONE: Usage = {
  input_tokens: 0,
  output_tokens: 0,
  cached_input_tokens: 0,
  calls: 0,
  cost_usd: 0,
  plan: false,
  models: [],
  model_ms: 0,
  started_at: null,
};

export const USED: Usage = {
  ...NONE,
  input_tokens: 1388,
  output_tokens: 81,
  calls: 1,
  cost_usd: 0.0021,
  models: ["claude-sonnet-5-5"],
  model_ms: 3100,
};

type Done = Extract<AgentEvent, { type: "done" }>;

/** A turn's last event: a final answer unless told otherwise. */
export function done(over: Partial<Done> = {}): Done {
  return {
    type: "done",
    stop: "final_answer",
    text: "ok",
    steps: 1,
    cost_usd: null,
    brain: null,
    model: null,
    failure: null,
    plan: false,
    usage: NONE,
    ...over,
  };
}

export async function* events(...list: AgentEvent[]): AsyncGenerator<AgentEvent> {
  for (const e of list) yield e;
}

/** Events with a pause before each, so a screen can be seen mid-reply. */
export async function* slowly(ms: number, ...list: AgentEvent[]): AsyncGenerator<AgentEvent> {
  for (const e of list) {
    await new Promise((r) => setTimeout(r, ms));
    yield e;
  }
}

export function memory(start: string | null = null): ConversationMemory {
  let id = start;
  return {
    get: () => id,
    set: (v) => {
      id = v;
    },
  };
}

export const NO_SPEND: Spend = {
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

export type Client = ChatClient &
  ApprovalsClient &
  PlaybooksClient &
  AboutClient &
  ConnectorsClient &
  ConnectorToolsClient &
  ImportClient &
  AccountsClient &
  ChatsClient &
  TrashClient &
  MemoryClient &
  PrivacyClient &
  ProjectsClient &
  ScheduleClient &
  GoalsClient &
  MediaClient &
  PeopleClient &
  HelpersClient &
  WorkflowsClient &
  ImagesClient &
  StoredImagesClient &
  LibraryClient &
  FeedClient &
  IdeasClient &
  SetupClient &
  UpdateClient &
  SpendingClient &
  ContextClient &
  QuietClient &
  LoginsClient &
  PersonaClient;

/** The presets the gateway offers (ADR 0081), for fakes. */
export const PERSONA_PRESETS: PersonaPreset[] = [
  {
    id: "friend",
    label: "Friend",
    blurb: "Warm and direct, a little funny, honest when you're wrong.",
  },
  { id: "aide", label: "Aide", blurb: "Calm and polished, like a chief of staff." },
  {
    id: "playful",
    label: "Playful",
    blurb: "More wit and personality; the answer still comes first.",
  },
  { id: "plain", label: "Plain", blurb: "No character: only Enzo's answering rules." },
  { id: "own", label: "Your own", blurb: "Your own words, in persona.md." },
];

/** A persona as the gateway shows it. */
export function personaOf(name = "Enzo", preset = "friend", text = ""): Persona {
  return {
    name,
    preset,
    problem: null,
    presets: PERSONA_PRESETS,
    words: {
      text,
      seen: text ? "w1" : null,
      problem: null,
      location: "~/.config/enzo/persona.md",
      limit: 2000,
    },
    name_limit: 24,
  };
}

/** An event stream with nothing to say: it stays open until the app closes it. */
const QUIET_OFF = { start: null, end: null, days: [], feed_only: [], held: 0 };

export async function* quiet(signal?: AbortSignal): AsyncGenerator<GatewayEvent> {
  await new Promise<void>((resolve) => {
    if (signal?.aborted) return resolve();
    signal?.addEventListener("abort", () => resolve(), { once: true });
  });
}

/** A workflow run as the gateway lists it. */
export function runOf(id: number, more: Partial<WorkflowRun> = {}): WorkflowRun {
  return {
    id,
    workflow: "compare-products",
    title: "Compare products",
    version: 1,
    fingerprint: "866ef7808edfc559",
    status: "running",
    inputs: { pages: ["https://a.example/kettle"] },
    conversation_id: "c1",
    started_by: "user",
    created_at: "2026-11-30T10:00:00Z",
    finished_at: null,
    steps: 3,
    steps_done: 1,
    calls: 2,
    cost_usd: 0.02,
    plan: false,
    error: null,
    result: null,
    ...more,
  };
}

/** A step of a workflow run as the gateway shows it. */
export function stepOf(index: number, more: Partial<WorkflowStep> = {}): WorkflowStep {
  return {
    id: index + 10,
    index,
    item_index: 0,
    step: "read",
    title: "Read a.example/kettle",
    item: "https://a.example/kettle",
    status: "done",
    input: "Read the product page at https://a.example/kettle",
    output: "Name: Steel kettle",
    helper: index + 20,
    chat_id: `s${index}`,
    brains: ["openai-mini"],
    models: ["gpt-6.2-mini"],
    calls: 2,
    tool_calls: 1,
    input_tokens: 1200,
    output_tokens: 188,
    cost_usd: 0.01,
    plan: false,
    started_at: "2026-11-30T10:00:00Z",
    finished_at: "2026-11-30T10:00:03Z",
    ms: 3400,
    waiting: null,
    ...more,
  };
}

/** A helper as the gateway lists it. */
export function helperOf(id: number, more: Partial<Helper> = {}): Helper {
  return {
    id,
    title: "Compare 5 laptops",
    status: "working",
    depth: 1,
    chat_id: `h${id}`,
    parent_id: "c1",
    conversation_id: "c1",
    coordinator_id: null,
    created_at: "2026-11-27T10:00:00Z",
    finished_at: null,
    steps: 4,
    calls: 5,
    cost_usd: 0.02,
    plan: false,
    plan_estimate_usd: null,
    tokens: 0,
    token_limit: null,
    waiting: null,
    ...more,
  };
}

/** An idea as the gateway sends it. */
export function idea(more: Partial<Idea> = {}): Idea {
  return {
    id: 1,
    text: "Learn the cello",
    why: null,
    source: "user",
    status: "open",
    created_at: new Date().toISOString(),
    closed_at: null,
    conversation_id: null,
    ...more,
  };
}

const PHONE_OFF = { on: false, server: "https://ntfy.sh", topic: null, subscribe: null };

export function fakeClient(overrides: Partial<Client> = {}): Client {
  const usage: ConversationUsage = { total: NONE, turns: [] };
  return {
    connections: async () => CONNECTIONS,
    connect: mock(async () => ({ replaced: null })),
    disconnect: mock(async () => ({
      method: "api_key",
      label: null,
      remote_sign_out: null,
      remote_failure: null,
    })),
    checkConnection: async () => ({ ok: true, detail: null }),
    startChatGPTSignIn: mock(async () => ({
      login_id: "l1",
      url: "http://127.0.0.1:8787/auth/chatgpt/l1",
    })),
    chatGPTSignIn: async () => ({
      status: "connected" as const,
      message: "Signed in with ChatGPT as ada@example.com.",
      first_time: true,
      usage_url: "https://chatgpt.com/settings/usage",
    }),
    startGoogleSignIn: mock(async () => ({
      login_id: "g1",
      url: "http://127.0.0.1:8787/auth/google/g1",
      needs_client: false,
      message: null,
    })),
    googleSignIn: async () => ({
      status: "connected" as const,
      message: "Connected Google as ada@example.com: Gmail (read, send, drafts).",
    }),
    setGoogleClient: mock(async () => {}),
    forgetGoogleClient: mock(async () => {}),
    startTavilySignIn: mock(async () => ({
      login_id: "t1",
      url: "http://127.0.0.1:8787/auth/tavily/t1",
    })),
    tavilySignIn: async () => ({
      status: "connected" as const,
      message: "Signed in with Tavily: web search uses your account's limits now.",
    }),
    startGitHubSignIn: mock(async () => ({
      login_id: "gh1",
      verification_url: "https://github.com/login/device",
      user_code: "ABCD-1234",
      interval: 0.001,
      expires_in: 900,
    })),
    gitHubSignIn: async () => ({
      status: "connected" as const,
      message: "Connected GitHub as octocat.",
    }),
    cancelGitHubSignIn: mock(async () => ({ status: "failed" as const, message: null })),
    cancelChatGPTSignIn: mock(async () => ({
      status: "failed" as const,
      message: null,
      first_time: false,
      usage_url: "",
    })),
    cancelGoogleSignIn: mock(async () => ({ status: "failed" as const, message: null })),
    cancelTavilySignIn: mock(async () => ({ status: "failed" as const, message: null })),
    cancelConnectorSignIn: mock(async () => ({
      status: "failed" as const,
      message: null,
      preview: null,
    })),
    health: async () => ({ status: "ok", version: "1", env: "test" }),
    brains: async () => BRAINS,
    createConversation: async () => CONVERSATION,
    conversation: async () => CONVERSATION,
    messages: async () => [],
    usage: async () => usage,
    conversations: async () => [],
    renameConversation: mock(async () => {}),
    deleteConversation: mock(async () => {}),
    trashedConversations: async () => [],
    restoreConversation: mock(async () => {}),
    deleteForever: mock(async () => 1),
    emptyTrash: mock(async () => 0),
    mainChat: mock(async () => "main-chat"),
    pinConversation: mock(async () => {}),
    keepConversation: mock(async () => {}),
    forkConversation: mock(async () => ({ id: "forked", title: "Trip (fork)" })),
    exportConversation: mock(async () => ({
      path: "Exports/Trip 2026-12-07.md",
      name: "Trip 2026-12-07.md",
      location: "~/Enzo/Exports/Trip 2026-12-07.md",
      bytes: 2048,
      media_type: "text/markdown",
    })),
    searchConversations: mock(async () => ({ results: [], by_meaning: true })),
    findFiles: mock(async (): Promise<FoundFile[]> => []),
    ideas: mock(async () => []),
    addIdea: mock(async (text: string) => idea({ text })),
    closeIdea: mock(async (id: number, status: "started" | "dismissed") => idea({ id, status })),
    memories: async () => ({ memories: [], file: "~/Enzo/Memory.md" }),
    goals: async () => ({ goals: [], file: "~/Enzo/Goals.md" }),
    media: async () => MEDIA,
    setMediaLimit: mock(async (usd: number | null) => ({
      ...MEDIA,
      limit_usd: usd,
      limit_chosen: true,
    })),
    people: async () => ({ people: [], file: "~/Enzo/People.md" }),
    person: mock(async () => {
      throw new Error("no person");
    }),
    tracked: async () => [],
    scheduled: async () => [],
    brief: async () => ({
      headline: "Fri 4 Dec: nothing on record.",
      text: "Fri 4 Dec: nothing on record.",
    }),
    cancelScheduled: mock(async () => {}),
    conversationScheduled: async () => [],
    helpers: async () => [],
    stopHelper: mock(async (id: number) => ({ stopped: true, helper: helperOf(id) })),
    conversationHelpers: async () => [],
    workflows: async () => [],
    startWorkflow: mock(async () => runOf(1)),
    workflowRuns: async () => [],
    workflowRun: mock(async (id: number) => ({
      ...runOf(id),
      plan_steps: [{ name: "read", title: "Read {item}", each: "pages" }],
      step_runs: [stepOf(0)],
    })),
    stopWorkflowRun: mock(async (id: number) => ({ stopped: true, run: runOf(id) })),
    conversationWorkflows: async () => [],
    watches: async () => [],
    checkWatch: mock(async () => {
      throw new Error("no watch");
    }),
    enableWatch: mock(async () => {
      throw new Error("no watch");
    }),
    cancelWatch: mock(async () => {}),
    events: quiet,
    image: mock(async (_id: string): Promise<Blob> => {
      throw new Error("no such image");
    }),
    uploadImage: mock(async (_data: unknown, options?: { name?: string }) => ({
      id: "img_0123456789abcdef",
      media_type: "image/png",
      width: 1456,
      height: 819,
      bytes: 1000,
      name: options?.name ?? null,
      stripped: [],
    })),
    library: mock(async () => ({ items: [], folder: "~/Enzo", by_meaning: true })),
    feed: mock(async () => ({ items: [], unread: 0, seen_at: null })),
    feedSeen: mock(async () => ({ items: [], unread: 0, seen_at: null })),
    update: mock(async () => ({
      current: "0.1.0",
      latest: "0.1.0",
      available: false,
      can_update: false,
      how: null,
      notes: "https://github.com/Atishay8192261/Enzo/releases",
    })),
    applyUpdate: mock(async () => {
      throw new Error("not in this test");
    }),
    spending: mock(async (zone: string, days = 30) => ({
      zone,
      days,
      today: NO_SPEND,
      week: NO_SPEND,
      total: NO_SPEND,
      by_enzo: NO_SPEND,
      per_day: [],
      per_model: [],
      top_chats: [],
    })),
    context: mock(async (): Promise<ContextUse | null> => null),
    phone: mock(async () => PHONE_OFF),
    phoneOn: mock(async (server?: string) => ({
      on: true,
      server: server ?? "https://ntfy.sh",
      topic: "t0p1c",
      subscribe: `${server ?? "https://ntfy.sh"}/t0p1c`,
    })),
    phoneOff: mock(async () => PHONE_OFF),
    phoneTest: mock(async () => true),
    logins: mock(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginsSetup: mock(async (_passphrase: string) => ({
      set_up: true,
      unlocked: true,
      logins: [],
    })),
    loginsUnlock: mock(async (_passphrase: string) => ({
      set_up: true,
      unlocked: true,
      logins: [],
    })),
    loginsLock: mock(async () => ({ set_up: true, unlocked: false, logins: [] })),
    loginAdd: mock(async (site: string, username: string, _password: string) => ({
      id: "l1",
      site,
      username,
    })),
    loginDelete: mock(async (_id: string) => ({ set_up: true, unlocked: false, logins: [] })),
    draftReplies: mock(async () => ({ on: false, words: "Draft replies are off." })),
    setDraftReplies: mock(async (on: boolean) => ({
      on,
      words: on ? "Draft replies are on." : "Draft replies are off.",
    })),
    quiet: mock(async () => QUIET_OFF),
    setQuiet: mock(async (start: string, end: string) => ({ ...QUIET_OFF, start, end })),
    setQuietDays: mock(async (days: string[]) => ({ ...QUIET_OFF, days })),
    setQuietFeedOnly: mock(async (kinds: string[]) => ({ ...QUIET_OFF, feed_only: kinds })),
    quietOff: mock(async () => QUIET_OFF),
    file: mock(async () => new Blob(["x"])),
    keepInLibrary: mock(async () => {
      throw new Error("not in this test");
    }),
    libraryText: mock(async () => {
      throw new Error("not in this test");
    }),
    removeFromLibrary: mock(async () => {
      throw new Error("not in this test");
    }),
    uploadDocument: mock(async (_data: unknown, options: { name: string }) => ({
      path: `Documents/${options.name}`,
      name: options.name,
      location: `~/Enzo/Documents/${options.name}`,
      bytes: 4,
      media_type: "application/pdf",
    })),
    forgetMemory: mock(async () => {}),
    setMemoryAlways: mock(async () => {
      throw new Error("not in this test");
    }),
    setMemoryQuiet: mock(async (id: number, quiet: boolean) => ({
      id,
      text: "A memory.",
      kind: "fact" as const,
      about: null,
      said_by: "user" as const,
      happened_on: null,
      learned_at: "2026-11-20T10:00:00Z",
      chat: null,
      conversation_id: null,
      source: "you said",
      quiet,
    })),
    privacyRules: async () => [],
    removePrivacyRule: mock(async () => {}),
    projects: async () => [],
    grantProject: mock(async (folder: string) => ({ id: 1, name: "app", folder, path: folder })),
    revokeProject: mock(async () => ({
      id: 1,
      name: "app",
      folder: "~/code/app",
      path: "/h/code/app",
    })),
    // Setup was finished: the chat opens (Setup.test.tsx starts it on purpose).
    setup: async () => ({ done: true, finished_at: "2026-12-01T10:00:00Z", mac: false }),
    finishSetup: mock(async () => ({
      done: true,
      finished_at: "2026-12-03T10:00:00Z",
      mac: false,
    })),
    desktopPermissions: mock(async () => ({ ok: true, checks: [] })),
    chooseBrain: mock(async () => {}),
    send: () => events(),
    resume: () => events(),
    decide: mock(async () => {}),
    sessionApprovals: mock(async () => []),
    playbooks: mock(async () => ({ folder: "~/.config/enzo/skills", playbooks: [] })),
    about: mock(async () => ({
      text: "",
      seen: null,
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    })),
    saveAbout: mock(async (text: string) => ({
      text,
      seen: "h1",
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    })),
    openAbout: mock(async () => ({ location: "~/.config/enzo/about.md", opened: false })),
    persona: mock(async () => personaOf()),
    choosePersona: mock(async (edit: PersonaEdit) =>
      personaOf(edit.name?.trim() || "Enzo", edit.preset ?? "friend"),
    ),
    savePersonaWords: mock(async (text: string) => personaOf("Enzo", "friend", text)),
    openPersona: mock(async () => ({ location: "~/.config/enzo/persona.md", opened: false })),
    connectors: mock(async (): Promise<Connector[]> => []),
    checkConnector: mock(
      async (spec: ConnectorSpec): Promise<ConnectorPreview> => ({
        name: spec.name,
        label: "Notes",
        tools: [
          { name: "search_notes", title: "Find notes.", changes: false },
          { name: "add_note", title: "Add a note.", changes: true },
        ],
      }),
    ),
    addConnector: mock(
      async (spec: ConnectorSpec): Promise<Connector> => ({
        name: spec.name,
        label: "Notes",
        transport: spec.url ? ("http" as const) : ("stdio" as const),
        where: spec.url ?? spec.command ?? "",
        has_key: false,
        sign_in: spec.sign_in ?? false,
        state: "working" as const,
        detail: null,
        tools: [],
      }),
    ),
    recheckConnector: mock(async (): Promise<Connector> => {
      throw new Error("no connector");
    }),
    removeConnector: mock(async () => {}),
    setConnectorTool: mock(async (): Promise<Connector> => {
      throw new Error("no connector");
    }),
    startConnectorSignIn: mock(async () => ({
      login_id: "login-1",
      url: "http://127.0.0.1:8787/auth/mcp/login-1",
    })),
    signInAgainConnector: mock(async () => ({
      login_id: "login-2",
      url: "http://127.0.0.1:8787/auth/mcp/login-2",
    })),
    connectorSignIn: mock(async () => ({
      status: "connected" as const,
      message: null,
      preview: null,
    })),
    importPrompt: mock(async () => "List everything you remember about me"),
    sensitiveTopics: mock(async () => ({ on: false, words: "Enzo remembers sensitive topics." })),
    setSensitiveTopics: mock(async (on: boolean) => ({
      on,
      words: on ? "Enzo keeps sensitive topics out of memory." : "Enzo remembers sensitive topics.",
    })),
    readImport: mock(async (): Promise<ImportRow[]> => []),
    saveImport: mock(async () => ({ memories: 0, people: 0, skipped: [] as string[] })),
    playbook: mock(async (name: string) => ({
      name,
      title: name,
      when: null,
      source: "built-in" as const,
      replaces_builtin: false,
      location: null,
      problem: null,
      text: "",
      seen: null,
    })),
    savePlaybook: mock(async (name: string, text: string) => ({
      name,
      title: name,
      when: null,
      source: "yours" as const,
      replaces_builtin: false,
      location: `~/.config/enzo/skills/${name}.md`,
      problem: null,
      text,
      seen: "saved",
    })),
    openPlaybook: mock(async (name: string) => ({
      location: `~/.config/enzo/skills/${name}.md`,
      opened: false,
    })),
    deletePlaybook: mock(async () => {}),
    revokeSessionApproval: mock(async () => {}),
    stop: mock(async () => false),
    queue: mock(async () => {}),
    takeBack: mock(async () => null),
    reorderWaiting: mock(async () => {}),
    live: () => events(),
    ...overrides,
  };
}

export type Screen = Awaited<ReturnType<typeof testRender>>;

export interface ScreenOptions {
  onQuit?: (code?: number) => void;
  openUrl?: (url: string) => Promise<void>;
  copy?: (text: string) => Promise<boolean>;
  memory?: ConversationMemory;
  width?: number;
  height?: number;
  /** Text to wait for before the test starts. */
  ready?: string;
  healthEveryMs?: number;
  /** A terminal that reports keys with the kitty protocol (Shift+Enter told apart from Enter). */
  kitty?: boolean;
  /** A fresh chat (`enzo`, the default) or the last one (`enzo --continue`). */
  start?: Start;
  /** What the terminal says it supports once it answers (e.g. the kitty keyboard protocol). */
  terminal?: Partial<TerminalCapabilities>;
  /** How images show in the transcript; off unless a test says. */
  images?: "off" | "kitty" | "sixel";
  /** The system clipboard's image, for Ctrl+V. */
  readClipboard?: () => Promise<{ bytes: Uint8Array; type: string } | null>;
  /** Where "Save a copy" puts Library files. */
  downloads?: string;
  /** `enzo setup`: the guided setup even when it was finished before. */
  setup?: "auto" | "now";
  /** The terminal's bell. */
  bell?: () => void;
  /** Takes the handoff before a restart onto a new Enzo. */
  onRestart?: (r: Restart) => void;
  /** Unsent text handed over by the app before an update. */
  draft?: string;
}

/** The app on a test screen, ready to type into. */
export async function screen(client: Client, options: ScreenOptions = {}): Promise<Screen> {
  const s = await mount(
    <App
      client={client}
      memory={options.memory ?? memory()}
      onQuit={options.onQuit ?? (() => {})}
      openUrl={options.openUrl ?? (async () => {})}
      copy={options.copy ?? (async () => true)}
      version="0.1.0"
      healthEveryMs={options.healthEveryMs ?? 60_000}
      start={options.start ?? "fresh"}
      readClipboard={options.readClipboard ?? (async () => null)}
      showImages={options.images ?? "off"}
      {...(options.downloads ? { downloads: () => options.downloads as string } : {})}
      {...(options.setup ? { setup: options.setup } : {})}
      bell={options.bell ?? (() => {})}
      {...(options.onRestart ? { onRestart: options.onRestart } : {})}
      {...(options.draft ? { draft: options.draft } : {})}
    />,
    {
      width: options.width ?? 90,
      height: options.height ?? 34,
      ...(options.kitty ? { kittyKeyboard: true } : {}),
    },
    options.ready ?? "Message Enzo",
  );
  if (options.terminal) answer(s, options.terminal);
  return s;
}

/** The terminal answers the capability queries, as a real one does shortly after start. */
export function answer(s: Screen, capabilities: Partial<TerminalCapabilities>): void {
  const renderer = s.renderer as unknown as { _capabilities: TerminalCapabilities | null };
  renderer._capabilities = {
    ...(renderer._capabilities ?? {}),
    ...capabilities,
  } as TerminalCapabilities;
  s.renderer.emit("capabilities", renderer._capabilities);
}

/** Render inside act() (start-up work is async), then wait for the first expected screen. */
export async function mount(
  node: React.ReactNode,
  size: { width: number; height: number; kittyKeyboard?: boolean },
  ready: string,
): Promise<Screen> {
  let setup: Screen | undefined;
  await act(async () => {
    // Like the real app (bin.tsx): Ctrl+C is the app's to handle, not the renderer's.
    setup = await testRender(node, { ...size, exitOnCtrlC: false });
  });
  if (!setup) throw new Error("render failed");
  const s = setup;
  // Tear down inside act() too: unmounting the root updates React.
  s[Symbol.asyncDispose] = () => act(() => s.dispose());
  await until(s, ready);
  return s;
}

/** Type a line and press Enter, inside act() like any user-driven update. */
export async function enter(s: Screen, text: string): Promise<void> {
  await type(s, text);
  await act(async () => {
    s.mockInput.pressEnter();
  });
}

export async function type(s: Screen, text: string): Promise<void> {
  await act(async () => {
    await s.mockInput.typeText(text);
  });
  await settle(s);
}

export async function press(
  s: Screen,
  key: string,
  modifiers?: { ctrl?: boolean; shift?: boolean; meta?: boolean },
): Promise<void> {
  await act(async () => {
    s.mockInput.pressKey(key, modifiers);
  });
  await settle(s);
}

export async function arrow(
  s: Screen,
  direction: "up" | "down" | "left" | "right",
  modifiers?: { shift?: boolean },
) {
  await act(async () => {
    s.mockInput.pressArrow(direction, modifiers);
  });
  await settle(s);
}

/** A mocked send that records its calls, typed like the real one. */
export function sender(make: () => AsyncGenerator<AgentEvent> = () => events(done())) {
  return mock((_id: string, _text: string, _context?: unknown) => make());
}

export async function paste(s: Screen, text: string): Promise<void> {
  await act(async () => {
    await s.mockInput.pasteBracketedText(text);
  });
  await settle(s);
}

/** Let React and the renderer catch up with real time (OpenTUI's own wait does not). */
export async function settle(s: Screen, ms = 30): Promise<string> {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms));
  });
  await s.flush();
  return s.captureCharFrame();
}

/** Wait for text on screen while letting real time pass, so async work (streams, network) runs. */
export async function until(s: Screen, text: string | RegExp, ms = 3000): Promise<string> {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const frame = await settle(s, 10);
    if (typeof text === "string" ? frame.includes(text) : text.test(frame)) return frame;
  }
  throw new Error(`never saw ${String(text)} on screen:\n${s.captureCharFrame()}`);
}

/** Wait until text is gone from the screen. */
export async function gone(s: Screen, text: string, ms = 3000): Promise<string> {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const frame = await settle(s, 10);
    if (!frame.includes(text)) return frame;
  }
  throw new Error(`"${text}" stayed on screen:\n${s.captureCharFrame()}`);
}

/** The screen's lines, trimmed on the right. */
export const lines = (frame: string) => frame.split("\n").map((l) => l.trimEnd());
