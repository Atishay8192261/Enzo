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
  SpendingClient,
} from "@enzo/chat";
import { NO_USAGE } from "@enzo/chat";
import type {
  AgentEvent,
  Card,
  ChatSummary,
  Conversation,
  FeedItem,
  FoundFile,
  GatewayEvent,
  Goal,
  Helper,
  Idea,
  LibraryItem,
  MediaOverview,
  PersonaEdit,
  Project,
  Scheduled,
  StoredMessage,
  WorkflowRun,
} from "@enzo/sdk";
import { GatewayError, type Usage, type Used } from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { App } from "./App.tsx";
import { Cards } from "./Cards.tsx";
import { Goals } from "./Goals.tsx";
import { FrontPage, type HomeClient } from "./Home.tsx";
import { Library, parseCsv } from "./Library.tsx";
import { Markdown } from "./Markdown.tsx";
import { personaOf } from "./persona.testing.ts";
import { place } from "./places.testing.ts";
import { RunningNow } from "./Running.tsx";
import type { UpdateClient } from "./Update.tsx";
import { MAX_MS, type VoiceClient } from "./Voice.tsx";
import {
  type BoardClient,
  CHATS_MOST,
  CHATS_PAGE,
  chatName,
  groupChats,
  SEARCH_MOST,
  since,
} from "./Workbench.tsx";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

const VOICE_OFF = {
  available: false,
  reason: "Voice notes need an OpenAI API key: connect one with /login openai.",
  account: "OpenAI",
  model: "gpt-transcribe",
  per_minute_usd: 0.0045,
};

type Client = ChatClient &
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
  HomeClient &
  BoardClient &
  VoiceClient &
  UpdateClient;

/** A live event stream with nothing to say: it opens (as the SDK says) and stays open until
 * the app closes it. */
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

const DONE = {
  type: "done" as const,
  stop: "final_answer" as const,
  steps: 1,
  cost_usd: null,
  brain: null,
  model: null,
  failure: null,
  plan: false,
  usage: NO_USAGE,
};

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

const MEDIA: MediaOverview = {
  spent_today_usd: 0.4,
  limit_usd: 2,
  limit_chosen: false,
  made_today: 3,
  unknown_costs_today: 0,
  makers: [],
  recent: [],
};

function client(overrides: Partial<Client> = {}): Client {
  const conversation = { id: "c1", kind: "main" as const, title: null, brain: null };
  const none = async () => {
    throw new Error("not in this test");
  };
  return {
    uploadImage: vi.fn(none),
    connections: async () => [],
    connect: vi.fn(none),
    disconnect: vi.fn(none),
    checkConnection: none,
    startChatGPTSignIn: none,
    chatGPTSignIn: none,
    startGoogleSignIn: none,
    googleSignIn: none,
    setGoogleClient: vi.fn(none),
    startGitHubSignIn: none,
    gitHubSignIn: none,
    cancelGitHubSignIn: none,
    health: async () => ({ status: "ok", version: "1", env: "test" }),
    brains: async () => [],
    createConversation: async () => conversation,
    keepConversation: vi.fn(async () => {}),
    conversation: async () => conversation,
    messages: async () => [],
    chooseBrain: vi.fn(async () => {}),
    send: () => events(),
    resume: () => events(),
    decide: vi.fn(async () => {}),
    sessionApprovals: vi.fn(async () => []),
    revokeSessionApproval: vi.fn(async () => {}),
    stop: vi.fn(async () => false),
    usage: async () => ({ total: NO_USAGE, turns: [] }),
    conversationScheduled: async () => [],
    file: vi.fn(async () => new Blob(["x"])),
    library: vi.fn(async () => ({ items: [], folder: "~/Enzo", by_meaning: true })),
    keepInLibrary: vi.fn(none),
    libraryText: vi.fn(none),
    removeFromLibrary: vi.fn(none),
    uploadDocument: vi.fn(async (_d: unknown, o: { name: string }) => ({
      path: `Documents/${o.name}`,
      name: o.name,
      location: `~/Enzo/Documents/${o.name}`,
      bytes: 4,
      media_type: "application/pdf",
    })),
    goals: vi.fn(async () => ({ goals: [], file: null })),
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
    pinConversation: vi.fn(async () => {}),
    // No brief here: an older gateway, or Google not connected (the front page leaves it out).
    brief: vi.fn(async () => {
      throw new Error("HTTP 503: the brief is not running");
    }),
    scheduled: vi.fn(async () => []),
    cancelScheduled: vi.fn(async () => {}),
    helpers: vi.fn(async () => []),
    stopHelper: vi.fn(none),
    workflowRuns: vi.fn(async () => []),
    stopWorkflowRun: vi.fn(none),
    watches: vi.fn(async () => []),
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
    projects: vi.fn(async () => []),
    grantProject: vi.fn(none),
    revokeProject: vi.fn(none),
    media: vi.fn(async () => MEDIA),
    spending: vi.fn(async () => NO_SPENDING),
    context: vi.fn(async () => null),
    quiet: vi.fn(async () => QUIET_OFF),
    setQuiet: vi.fn(async (start: string, end: string) => ({ ...QUIET_OFF, start, end })),
    setQuietDays: vi.fn(async (days: string[]) => ({ ...QUIET_OFF, days })),
    setQuietFeedOnly: vi.fn(async (kinds: string[]) => ({ ...QUIET_OFF, feed_only: kinds })),
    quietOff: vi.fn(async () => QUIET_OFF),
    phone: vi.fn(async () => PHONE_OFF),
    phoneOn: vi.fn(async () => PHONE_OFF),
    phoneOff: vi.fn(async () => PHONE_OFF),
    phoneTest: vi.fn(async () => false),
    logins: vi.fn(async () => ({ set_up: false, unlocked: false, logins: [] })),
    loginsSetup: vi.fn(none),
    loginsUnlock: vi.fn(none),
    loginsLock: vi.fn(none),
    loginAdd: vi.fn(none),
    loginDelete: vi.fn(none),
    setMediaLimit: vi.fn(none),
    playbooks: vi.fn(async () => ({ folder: "~/.config/enzo/skills", playbooks: [] })),
    about: vi.fn(async () => ({
      text: "",
      seen: null,
      problem: null,
      location: "~/.config/enzo/about.md",
      limit: 3000,
    })),
    saveAbout: vi.fn(),
    openAbout: vi.fn(),
    persona: vi.fn(async () => personaOf()),
    choosePersona: vi.fn(async (edit: PersonaEdit) =>
      personaOf(edit.name?.trim() || "Enzo", edit.preset ?? "friend"),
    ),
    savePersonaWords: vi.fn(async (text: string) => personaOf("Enzo", "friend", text)),
    openPersona: vi.fn(async () => ({ location: "~/.config/enzo/persona.md", opened: false })),
    connectors: vi.fn(async () => []),
    checkConnector: vi.fn(),
    addConnector: vi.fn(),
    recheckConnector: vi.fn(),
    removeConnector: vi.fn(),
    startConnectorSignIn: vi.fn(),
    signInAgainConnector: vi.fn(),
    connectorSignIn: vi.fn(),
    importPrompt: vi.fn(async () => ""),
    sensitiveTopics: vi.fn(async () => ({ on: false, words: "" })),
    setSensitiveTopics: vi.fn(async (on: boolean) => ({ on, words: "" })),
    memories: vi.fn(async () => ({ memories: [], file: null })),
    forgetMemory: vi.fn(),
    setMemoryQuiet: vi.fn(),
    readImport: vi.fn(),
    saveImport: vi.fn(),
    playbook: vi.fn(),
    savePlaybook: vi.fn(),
    openPlaybook: vi.fn(),
    deletePlaybook: vi.fn(),
    ...overrides,
  } as Client;
}

const OPTIONS: Card = {
  kind: "options",
  title: "Hotels in Lisbon",
  items: [
    { title: "Casa Alfama", price: "€120", detail: "Old town, quiet", note: "Best value" },
    {
      title: "Baixa Rooms",
      price: "€95",
      source: "javascript:alert(1)",
      site: "evil",
    },
  ],
};

describe("cards (spec §10.3)", () => {
  it("draw each item; picking an option fills the composer; a bad source is not a link", () => {
    const chose = vi.fn();
    render(<Cards cards={[OPTIONS]} onChoose={chose} />);
    const card = screen.getByRole("region", { name: "Hotels in Lisbon" });
    expect(within(card).getByText("Casa Alfama")).toBeTruthy();
    expect(within(card).getByText("Best value")).toBeTruthy();
    expect(within(card).queryByRole("link")).toBeNull();
    fireEvent.click(within(card).getAllByRole("button", { name: "Choose" })[1] as HTMLElement);
    expect(chose).toHaveBeenCalledWith("I'll go with 2: Baixa Rooms");
  });

  it("arrive with the reply, and a choice lands in the composer to send", async () => {
    const products: Card = {
      kind: "products",
      title: "Kettles",
      items: [
        {
          title: "Steel kettle",
          price: "£29.99",
          source: "https://www.argos.co.uk/p/1",
          site: "argos.co.uk/p/1",
        },
      ],
    };
    const c = client({
      send: () => events({ ...DONE, text: "Two picks.", cards: [OPTIONS, products] }),
    });
    render(<App client={c} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hotels?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const reply = (await screen.findByText("Two picks.")).closest("li") as HTMLElement;
    const link = within(reply).getByRole("link", { name: "argos.co.uk/p/1" });
    expect(link.getAttribute("href")).toBe("https://www.argos.co.uk/p/1");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    fireEvent.click(within(reply).getAllByRole("button", { name: "Choose" })[0] as HTMLElement);
    expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe(
      "I'll go with 1: Casa Alfama",
    );
  });
});

describe("prices nothing Enzo read (ADR 0079)", () => {
  it("are named under the reply", async () => {
    const c = client({
      send: () => events({ ...DONE, text: "A copper kettle is about £59.", unchecked: ["£59"] }),
    });
    render(<App client={c} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "kettles?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const reply = (await screen.findByText("A copper kettle is about £59.")).closest(
      "li",
    ) as HTMLElement;
    expect(
      within(reply).getByText("Not checked live: £59. Ask Enzo to check before you rely on it."),
    ).toBeTruthy();
  });
});

describe("sources of unkept results (ADR 0080)", () => {
  it("follow the reply: Google Maps as written, never translated, and a link per source", async () => {
    const source = {
      service: "Google Maps",
      title: "Blue Bottle",
      url: "https://maps.google.com/?cid=1",
    };
    const c = client({
      send: () => events({ ...DONE, text: "Blue Bottle opens at 7.", sources: [source] }),
    });
    render(<App client={c} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "coffee?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const reply = (await screen.findByText("Blue Bottle opens at 7.")).closest("li") as HTMLElement;
    const service = within(reply).getByText("Google Maps");
    expect(service.getAttribute("translate")).toBe("no");
    const link = within(reply).getByRole("link", { name: "Blue Bottle" });
    expect(link.getAttribute("href")).toBe("https://maps.google.com/?cid=1");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  });
});

describe("a fallback brain's answer (spec §1.3.4)", () => {
  const fallback = { answered: "gpt-6.2-sol", failed: "claude-sonnet-5-5", reason: "rate_limit" };

  async function replyWith(usage: Usage, text: string) {
    const c = client({ send: () => events({ ...DONE, text, usage }) });
    render(<App client={c} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "tea?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    return (await screen.findByText(text)).closest("li") as HTMLElement;
  }

  it("is one quiet line under the reply", async () => {
    const reply = await replyWith(
      { ...NO_USAGE, calls: 2, models: ["gpt-6.2-sol"], fallback },
      "From the backup.",
    );
    expect(
      within(reply).getByText(
        "Answered by gpt-6.2-sol — claude-sonnet-5-5 was unavailable (rate limit).",
      ),
    ).toBeTruthy();
  });

  it("shows nothing when the first choice answered", async () => {
    const reply = await replyWith({ ...NO_USAGE, calls: 1, models: ["m"] }, "Fine.");
    expect(within(reply).queryByText(/was unavailable/)).toBeNull();
  });
});

describe("what Enzo used (ADR 0084)", () => {
  async function replyWith(used: Used | null, text: string) {
    const c = client({ send: () => events({ ...DONE, text, used }) });
    render(<App client={c} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "tea?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    return (await screen.findByText(text)).closest("li") as HTMLElement;
  }

  it("is a small line under the reply that opens to the memories and past chats", async () => {
    const reply = await replyWith(
      { memories: ["Likes oolong tea", null], chats: ["Trip to Lisbon"] },
      "Oolong it is.",
    );
    const line = within(reply).getByText("Used 2 memories, 1 past chat");
    expect(line.closest("details")?.hasAttribute("open")).toBe(false);
    const items = within(reply)
      .getAllByRole("listitem")
      .map((li) => li.textContent);
    expect(items).toEqual([
      "Likes oolong tea",
      "a memory you have since forgotten or changed",
      "Trip to Lisbon",
    ]);
  });

  it("shows nothing when nothing was recalled", async () => {
    const reply = await replyWith(null, "Lima.");
    expect(within(reply).queryByText(/^Used /)).toBeNull();
  });
});

describe("citations (spec §10.3)", () => {
  it("show as sources, with punctuation before them", () => {
    const { container } = render(
      <Markdown text="Kettles start at £30 [argos.co.uk/k](https://www.argos.co.uk/k). See [the guide](https://x.org/g)." />,
    );
    const cite = screen.getByRole("link", { name: "argos.co.uk/k" });
    expect(cite.className).toBe("cite");
    expect(screen.getByRole("link", { name: "the guide" }).className).toBe("");
    expect(container.textContent).toBe("Kettles start at £30. argos.co.uk/k See the guide.");
  });
});

const ITEM: LibraryItem = {
  id: 7,
  path: "trip/budget.csv",
  title: "Trip budget",
  kind: "sheet",
  origin: "delivered",
  conversation_id: "c1",
  chat: "Lisbon",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  location: "~/Enzo/trip/budget.csv",
  bytes: 120,
  media_type: "text/csv",
};

describe("the Library (spec §10.2)", () => {
  it("searches, opens a sheet as a table, and moves an item to the trash after a yes", async () => {
    const library = vi.fn(async (q?: string) => ({
      items: q === "nothing" ? [] : [ITEM],
      folder: "~/Enzo",
      by_meaning: q !== "nothing",
    }));
    const removeFromLibrary = vi.fn(async () => ITEM);
    const c = client({
      library,
      removeFromLibrary,
      libraryText: vi.fn(async () => ({
        item: ITEM,
        text: 'Item,Cost\r\nHotel,"1,200"\r\n',
        truncated: false,
        pages: null,
      })),
    });
    render(<Library client={c} />);
    expect(await screen.findByText("Trip budget")).toBeTruthy();
    expect(screen.getByText(/Sheet · 120 bytes · Made in “Lisbon”/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Search your Library"), {
      target: { value: "nothing" },
    });
    expect(await screen.findByText("Nothing matches.")).toBeTruthy();
    // Search by meaning is off here: the list says it searched by words only.
    expect(screen.getByText(/Searched by words only/)).toBeTruthy();
    expect(library).toHaveBeenLastCalledWith("nothing", undefined);
    fireEvent.change(screen.getByLabelText("Search your Library"), { target: { value: "" } });
    fireEvent.click(await screen.findByRole("button", { name: "Open" }));
    expect(await screen.findByRole("cell", { name: "1,200" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "← Library" }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    expect(removeFromLibrary).not.toHaveBeenCalled(); // asks first
    fireEvent.click(screen.getByRole("button", { name: "Move to trash" }));
    await waitFor(() => expect(removeFromLibrary).toHaveBeenCalledWith(7));
    expect(await screen.findByRole("status")).toHaveProperty(
      "textContent",
      "Moved “Trip budget” to the trash. It can still be recovered from ~/Enzo/.enzo/trash.",
    );
  });

  it("draws a kept web page in a sandbox where nothing runs", async () => {
    const page = { ...ITEM, kind: "web_page" as const, path: "trip/plan.html", title: "Plan" };
    const c = client({
      library: vi.fn(async () => ({ items: [page], folder: "~/Enzo", by_meaning: true })),
      file: vi.fn(async () => new Blob(["<h1>Plan</h1><script>alert(1)</script>"])),
    });
    render(<Library client={c} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open" }));
    const frame = (await screen.findByTitle("Plan")) as HTMLIFrameElement;
    expect(frame.getAttribute("sandbox")).toBe("");
    expect(frame.getAttribute("srcdoc")).toContain("<h1>Plan</h1>");
  });

  it("reads quoted CSV cells, doubled quotes and new lines inside quotes", () => {
    expect(parseCsv('a,"b ""c""","d\ne"\n1,2,3')).toEqual([
      ["a", 'b "c"', "d\ne"],
      ["1", "2", "3"],
    ]);
  });
});

const GOAL: Goal = {
  id: 3,
  title: "Renew my passport",
  status: "open",
  due_on: "2026-12-15",
  due: "Tue 15 Dec 2026",
  folder: "~/Enzo/passport",
  created_at: "2026-11-30T10:00:00Z",
  closed_at: null,
  chat: "Travel",
  conversation_id: "c1",
  steps: [
    {
      number: 1,
      text: "Get a photo",
      done: true,
      done_at: "2026-12-01T10:00:00Z",
      evidence: {
        evidence: "You said the photo is done",
        basis: "user_confirmed",
        source: null,
        happened_on: null,
        recorded_at: "2026-12-01T10:00:00Z",
        said: "you confirmed, 1 Dec 2026",
      },
    },
    { number: 2, text: "Send the form", done: false, done_at: null, evidence: null },
  ],
  check_ins: [
    {
      id: 9,
      kind: "reminder",
      text: "Passport check",
      schedule: "every Monday",
      next: "Mon 7 Dec",
    },
  ],
  closing: null,
  documents: [
    {
      path: "passport/form.pdf",
      name: "form.pdf",
      location: "~/Enzo/passport/form.pdf",
      bytes: 2000,
      media_type: "application/pdf",
    },
  ],
};

describe("the Goals view (spec §10.2)", () => {
  it("shows status, steps with evidence, check-ins and the goal's documents", async () => {
    const goals = vi.fn(async (which?: "open" | "closed") => ({
      goals: which === "closed" ? [] : [GOAL],
      file: "~/Enzo/Goals.md",
    }));
    render(<Goals client={client({ goals })} />);
    expect(await screen.findByText("Renew my passport")).toBeTruthy();
    expect(screen.getByText("Open", { selector: ".pill" })).toBeTruthy();
    expect(screen.getByText(/Due Tue 15 Dec 2026 · ~\/Enzo\/passport/)).toBeTruthy();
    expect(screen.getByText("You said the photo is done · you confirmed, 1 Dec 2026")).toBeTruthy();
    expect(screen.getByText(/Passport check · every Monday · next Mon 7 Dec/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Save form.pdf" })).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Finished" }));
    expect(await screen.findByText("No finished goals yet.")).toBeTruthy();
    expect(goals).toHaveBeenLastCalledWith("closed");
  });

  it("opens from the top bar, as does the Library", async () => {
    render(<App client={client()} />);
    fireEvent.click(await place("Goals"));
    expect(await screen.findByRole("dialog", { name: "Goals" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close goals" }));
    fireEvent.click(await place("Library"));
    expect(await screen.findByRole("dialog", { name: "Library" })).toBeTruthy();
  });
});

describe("the feed (spec §10.1)", () => {
  const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
  const reminder: FeedItem = {
    kind: "reminder",
    outcome: "delivered",
    task: null,
    text: "Water the plants",
    late: false,
    due: "Thu 09:00",
    at: minutesAgo(120),
    conversation_id: "c-home",
    chat_title: "Home",
    chat_id: null,
    needs_you: false,
    new: false,
  };
  const waiting: FeedItem = {
    ...reminder,
    kind: "task",
    outcome: "needs_approval",
    task: "Book the cheapest fare to Lisbon",
    text: "",
    at: minutesAgo(5),
    conversation_id: "c-trip",
    chat_title: "Trip to Lisbon",
    chat_id: "c-task",
    needs_you: true,
    new: true,
  };
  const feedOf = (items: FeedItem[]) => ({
    items,
    unread: items.filter((i) => i.new).length,
    seen_at: null,
  });

  it("counts what is new, lists it, marks it seen and opens the chat an item came from", async () => {
    const feed = vi.fn(async () => feedOf([waiting, reminder]));
    const feedSeen = vi.fn(async () => feedOf([{ ...waiting, new: false }, reminder]));
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: "Trip to Lisbon",
      brain: null,
    }));
    render(<App client={client({ feed, feedSeen, conversation })} />);
    fireEvent.click(await place("Feed, 1 new"));
    const panel = await screen.findByRole("dialog", { name: "Feed" });
    expect(
      await within(panel).findByText(
        "Book the cheapest fare to Lisbon: it waits for your approval in its own chat.",
      ),
    ).toBeTruthy();
    expect(within(panel).getByText("Reminder: Water the plants")).toBeTruthy();
    expect(within(panel).getByText("Needs your OK")).toBeTruthy();
    expect(within(panel).getAllByText("New")).toHaveLength(1);
    expect(panel.textContent).toContain("in “Home” · 2 h ago");
    await waitFor(() => expect(feedSeen).toHaveBeenCalledWith(waiting.at));
    expect(await place("Feed")).toBeTruthy(); // nothing new now
    fireEvent.click(within(panel).getByText("Reminder: Water the plants"));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-home"));
    expect(screen.queryByRole("dialog", { name: "Feed" })).toBeNull();
  });

  it("counts again when news arrives while the app is open", async () => {
    let now = feedOf([reminder]);
    const feed = vi.fn(async () => now);
    let push: (event: GatewayEvent) => void = () => {};
    async function* live(signal?: AbortSignal, opened?: () => void): AsyncGenerator<GatewayEvent> {
      opened?.();
      while (!signal?.aborted) {
        yield await new Promise<GatewayEvent>((resolve) => {
          push = resolve;
        });
      }
    }
    render(<App client={client({ feed, events: live })} />);
    expect(await place("Feed")).toBeTruthy();
    await waitFor(() => expect(feed).toHaveBeenCalled());
    now = feedOf([waiting, reminder]);
    push({
      kind: "reminder",
      reminder: 1,
      conversation_id: "c-home",
      words: "Water the plants",
    } as GatewayEvent);
    expect(await place("Feed, 1 new")).toBeTruthy();
  });

  it("counts at the start even when the live stream is held back (a proxy can)", async () => {
    const feed = vi.fn(async () => feedOf([waiting]));
    async function* held(signal?: AbortSignal): AsyncGenerator<GatewayEvent> {
      await new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve()));
    }
    render(<App client={client({ feed, events: held })} />);
    expect(await place("Feed, 1 new")).toBeTruthy();
  });

  it("never carries an unsent draft into the chat an item opens, and keeps it for its own", async () => {
    const work: FeedItem = { ...reminder, text: "Send the invoice", conversation_id: "c1" };
    const feed = vi.fn(async () => feedOf([reminder, work]));
    const send = vi.fn((_id: string, _text: string) => events({ ...DONE, text: "Done." }));
    let saved: (file: unknown) => void = () => {};
    const uploadDocument = vi.fn(
      (_d: unknown, o: { name: string }) =>
        new Promise((resolve) => {
          saved = () => resolve({ path: `Documents/${o.name}`, name: o.name });
        }),
    );
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(
      <App client={client({ feed, send, conversation, uploadDocument } as Partial<Client>)} />,
    );
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "Here is the invoice" } });
    const pdf = new File(["%PDF"], "invoice.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Image or document file"), { target: { files: [pdf] } });
    await waitFor(() => expect(uploadDocument).toHaveBeenCalled());

    const open = async (text: string) => {
      fireEvent.click(await place(/^Feed/));
      const panel = await screen.findByRole("dialog", { name: "Feed" });
      fireEvent.click(await within(panel).findByText(`Reminder: ${text}`));
    };
    await open("Water the plants");
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-home"));
    await waitFor(() =>
      expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe(""),
    );
    expect(screen.queryByRole("list", { name: "Documents to send" })).toBeNull();
    saved(null); // the upload ends while the user is in the other chat
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Thanks" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect(send.mock.calls[0]?.slice(0, 2)).toEqual(["c-home", "Thanks"]);

    await open("Send the invoice");
    await waitFor(() =>
      expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe(
        "Here is the invoice",
      ),
    );
    const chips = screen.getByRole("list", { name: "Documents to send" });
    expect(within(chips).getByText(/invoice\.pdf/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls[1]?.slice(0, 2)).toEqual([
      "c1",
      "Here is the invoice\n\nAttached: Documents/invoice.pdf",
    ]);
  });

  it("keeps a file picked after @ with its own chat's draft (Devin, #154)", async () => {
    const work: FeedItem = { ...reminder, text: "Send the plan", conversation_id: "c1" };
    const feed = vi.fn(async () => feedOf([reminder, work]));
    const send = vi.fn((_id: string, _text: string) => events({ ...DONE, text: "Done." }));
    const findFiles = vi.fn(
      async (_q: string): Promise<FoundFile[]> => [
        { path: "Documents/plan.docx", where: "Enzo folder" },
      ],
    );
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(<App client={client({ feed, send, conversation, findFiles } as Partial<Client>)} />);
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByLabelText("Message");
    fireEvent.change(box(), { target: { value: "Here is @pl" } });
    await screen.findByRole("list", { name: "Files" });
    fireEvent.keyDown(box(), { key: "Tab" });
    expect(box().value).toBe("Here is @Documents/plan.docx ");

    const open = async (text: string) => {
      fireEvent.click(await place(/^Feed/));
      const panel = await screen.findByRole("dialog", { name: "Feed" });
      fireEvent.click(await within(panel).findByText(`Reminder: ${text}`));
    };
    await open("Water the plants");
    await waitFor(() => expect(box().value).toBe(""));
    fireEvent.change(box(), { target: { value: "Thanks" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));

    await open("Send the plan");
    await waitFor(() => expect(box().value).toBe("Here is @Documents/plan.docx "));
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    expect(send.mock.calls[1]?.slice(0, 2)).toEqual([
      "c1",
      "Here is @Documents/plan.docx\n\nAttached: Documents/plan.docx",
    ]);
  });

  it("leads back to a chat the feed never lists, and to its draft", async () => {
    const feed = vi.fn(async () => feedOf([reminder])); // nothing from "c1"
    let n = 0;
    const createConversation = vi.fn(async () => ({
      id: n++ === 0 ? "c1" : "c-new",
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    // The reminder's chat holds the ask that made it.
    const messages = async (id: string): Promise<StoredMessage[]> =>
      id === "c-home"
        ? [
            { role: "user", parts: [{ type: "text", text: "Remind me to water the plants" }] },
            { role: "assistant", parts: [{ type: "text", text: "I will." }] },
          ]
        : [];
    render(<App client={client({ feed, createConversation, conversation, messages })} />);
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByRole("region", { name: "Welcome" });
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
    fireEvent.change(box(), { target: { value: "Half-written note" } });

    fireEvent.click(await place(/^Feed/));
    const panel = await screen.findByRole("dialog", { name: "Feed" });
    fireEvent.click(await within(panel).findByText("Reminder: Water the plants"));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-home"));
    await waitFor(() => expect(box().value).toBe(""));
    // A new chat from there: Back goes one step at a time.
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));

    fireEvent.click(await screen.findByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c-home"));
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c1"));
    await waitFor(() => expect(box().value).toBe("Half-written note"));
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
  });

  it("Back never returns to a chat with nothing in it", async () => {
    let n = 0;
    const createConversation = vi.fn(async () => ({
      id: `c${++n}`,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const feed = vi.fn(async () => feedOf([reminder]));
    render(<App client={client({ createConversation, conversation, feed })} />);
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.change(box(), { target: { value: "Plan my week" } }); // c1 has words in it
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2)); // c2, blank
    fireEvent.click(await place(/^Feed/));
    const panel = await screen.findByRole("dialog", { name: "Feed" });
    fireEvent.click(await within(panel).findByText("Reminder: Water the plants"));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c-home"));
    // One step back is the chat with words in it, not the blank one passed through.
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c1"));
    await waitFor(() => expect(box().value).toBe("Plan my week"));
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
  });

  it("picking an item of the chat already open shows it there, with no step back", async () => {
    const here: FeedItem = { ...reminder, conversation_id: "c1" };
    const feed = vi.fn(async () => feedOf([here]));
    let delivered = false; // the reminder arrives after the chat opened
    const conversationScheduled = vi.fn(async () =>
      delivered
        ? [
            {
              kind: "reminder" as const,
              task: null,
              text: "Water the plants",
              due_at: here.at,
              delivered_at: here.at,
              late: false,
              after: 0,
              outcome: "delivered" as const,
              due: "Thu 09:00",
              chat_id: null,
            },
          ]
        : [],
    );
    render(<App client={client({ feed, conversationScheduled })} />);
    await screen.findByRole("region", { name: "Welcome" });
    delivered = true;
    fireEvent.click(await place(/^Feed/));
    const panel = await screen.findByRole("dialog", { name: "Feed" });
    fireEvent.click(await within(panel).findByText("Reminder: Water the plants"));
    await waitFor(() => expect(conversationScheduled).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/Water the plants/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
  });

  it("keeps what was typed while the first chat was still opening", async () => {
    let opened: () => void = () => {};
    const createConversation = vi.fn(
      () =>
        new Promise<Conversation>((resolve) => {
          opened = () => resolve({ id: "c1", kind: "main", title: null, brain: null });
        }),
    );
    render(<App client={client({ createConversation })} />);
    await waitFor(() => expect(createConversation).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Plan my week" } });
    opened();
    expect(await screen.findByRole("region", { name: "Welcome" })).toBeTruthy();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe("Plan my week");
  });

  it("says so when nothing happened yet", async () => {
    render(<App client={client()} />);
    fireEvent.click(await place("Feed"));
    expect(await screen.findByText(/Nothing yet\. Reminders, scheduled reports/)).toBeTruthy();
  });
});

describe("New chat and Back", () => {
  const made = () => {
    let n = 0;
    return vi.fn(async () => ({
      id: `c${++n}`,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
  };

  it("New chat on a chat with nothing in it keeps that chat: no blank chats pile up", async () => {
    const createConversation = made();
    render(<App client={client({ createConversation })} />);
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByRole("region", { name: "Welcome" });
    expect(createConversation).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await act(async () => {});
    expect(createConversation).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(box()); // ready to type, as a new chat would be
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
    // Typed words are something: New chat then makes a chat, and Back finds the words.
    fireEvent.change(box(), { target: { value: "half a thought" } });
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(box().value).toBe(""));
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(box().value).toBe("half a thought"));
  });

  it("New chat on the main chat makes a chat, even before the main chat's first message", async () => {
    const createConversation = made();
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
      pinned: id === "main-chat",
    }));
    render(<App client={client({ createConversation, conversation })} />);
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.click(await place("Main chat"));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("main-chat"));
    expect(createConversation).toHaveBeenCalledTimes(1);
    // Kept open, the next message would start the main chat instead of a chat of its own.
    fireEvent.click(await place("New chat"));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));
  });

  it("New chat keeps an empty chat that stopped being main when another was made main", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    const createConversation = made();
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
      pinned: id.startsWith("main-"),
    }));
    // The second time, the main chat is a new one: the one made main was deleted.
    let mains = 0;
    const mainChat = vi.fn(async () => (++mains === 1 ? "main-chat" : "main-new"));
    const now = new Date().toISOString();
    const lisbon: ChatSummary = {
      id: "c-trip",
      title: "Weekend in Lisbon",
      brain: null,
      created_at: now,
      last_active: now,
      messages: 2,
    };
    const conversations = vi.fn(async () => [lisbon]);
    render(<App client={client({ createConversation, conversation, conversations, mainChat })} />);
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.click(await place("Main chat"));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("main-chat"));
    const rail = screen.getByRole("navigation", { name: "Chats and places" });
    fireEvent.click(
      await within(rail).findByRole("button", { name: "More for Weekend in Lisbon" }),
    );
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Make main chat" }));
    await act(async () => {});
    // The open chat is an ordinary empty one now: New chat keeps it instead of making another.
    fireEvent.click(within(rail).getByRole("button", { name: "New chat" }));
    await act(async () => {});
    expect(createConversation).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(screen.getByLabelText("Message"));
    // The main chat that replaced it is main by its own word: New chat leaves it.
    fireEvent.click(await place("Main chat"));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("main-new"));
    fireEvent.click(within(rail).getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));
  });

  it("New chat from the phone drawer leaves the cursor in the message box", async () => {
    render(<App client={client({ createConversation: made() })} />);
    await screen.findByRole("region", { name: "Welcome" });
    // The page behind the open drawer is inert: a focus call made before it closes is lost.
    fireEvent.click(screen.getByRole("button", { name: "Chats" }));
    const drawer = await screen.findByRole("navigation", { name: "Chats and places" });
    fireEvent.click(within(drawer).getByRole("button", { name: "New chat" }));
    await act(async () => {});
    expect(document.activeElement).toBe(screen.getByLabelText("Message"));
  });

  it("Back is gone when the chat it would reopen is already on screen", async () => {
    const createConversation = made();
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const travel: ChatSummary = {
      id: "c1",
      title: "Weekend in Lisbon",
      brain: null,
      created_at: new Date().toISOString(),
      last_active: new Date().toISOString(),
      messages: 1,
    };
    const conversations = vi.fn(async () => [travel]);
    render(<App client={client({ createConversation, conversation, conversations })} />);
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.change(box(), { target: { value: "Flights first" } }); // c1 has words in it
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2)); // c2, blank
    expect(screen.getByRole("button", { name: "Back to the previous chat" })).toBeTruthy();
    // The user goes back by the list instead: there is no chat behind this one to return to.
    fireEvent.click(await place("Weekend in Lisbon"));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c1"));
    await waitFor(() => expect(box().value).toBe("Flights first"));
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
  });
});

describe("documents the user drops in (ADR 0042)", () => {
  it("are saved first, shown, and named in the message that goes", async () => {
    const send = vi.fn((_id: string, _text: string) => events({ ...DONE, text: "Rent is 1200." }));
    const c = client({ send });
    render(<App client={c} />);
    const pdf = new File(["%PDF"], "lease.pdf", { type: "application/pdf" });
    fireEvent.change(await screen.findByLabelText("Image or document file"), {
      target: { files: [pdf] },
    });
    await waitFor(() =>
      expect(c.uploadDocument).toHaveBeenCalledWith(pdf, {
        name: "lease.pdf",
        type: "application/pdf",
        temporary: false,
      }),
    );
    const chips = screen.getByRole("list", { name: "Documents to send" });
    expect(within(chips).getByText(/lease\.pdf/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What is the rent?" } });
    await waitFor(() =>
      expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(
        false,
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalled());
    expect(send.mock.calls[0]?.[1]).toBe("What is the rent?\n\nAttached: Documents/lease.pdf");
    expect(screen.queryByRole("list", { name: "Documents to send" })).toBeNull();
  });
});

const APP: Project = { id: 1, name: "app", folder: "~/code/app", path: "/home/me/code/app" };

/** Settings, on one of its tabs (ADR 0074). */
async function openSettings(c: Client, tab: string) {
  render(<App client={c} />);
  fireEvent.click(await place("Settings"));
  const panel = await screen.findByRole("dialog", { name: "Settings" });
  fireEvent.click(within(panel).getByRole("tab", { name: tab }));
  return panel;
}

describe("side panels and the keyboard", () => {
  afterEach(() => vi.unstubAllGlobals());
  const wide = (matches: boolean) =>
    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => ({ matches, addEventListener: () => {}, removeEventListener: () => {} })),
    );

  it("gives focus back to the rail button that opened a panel, after Escape or Close", async () => {
    wide(true);
    render(<App client={client()} />);
    const goals = await screen.findByRole("button", { name: "Goals" });
    goals.focus();
    fireEvent.click(goals);
    const panel = await screen.findByRole("dialog", { name: "Goals" });
    expect(document.activeElement).toBe(within(panel).getByRole("button", { name: "Close" }));
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Goals" })).toBeNull());
    expect(document.activeElement).toBe(goals);

    const library = screen.getByRole("button", { name: "Library" });
    library.focus();
    fireEvent.click(library);
    const again = await screen.findByRole("dialog", { name: "Library" });
    fireEvent.click(within(again).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Library" })).toBeNull());
    expect(document.activeElement).toBe(library);
  });

  it("keeps the keyboard in an open panel: the app behind it is inert until it closes", async () => {
    // jsdom has no `inert` property: check the attribute a browser acts on.
    const { container } = render(<App client={client()} />);
    const app = container.querySelector(".app");
    fireEvent.click(await place("Goals"));
    const panel = await screen.findByRole("dialog", { name: "Goals" });
    expect(app?.hasAttribute("inert")).toBe(true);
    expect(app?.contains(panel)).toBe(false);
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Goals" })).toBeNull());
    expect(app?.hasAttribute("inert")).toBe(false);
  });

  it("gives focus to ☰ when the panel was opened from the drawer, which is gone by then", async () => {
    wide(false);
    render(<App client={client()} />);
    const goals = await place("Goals");
    goals.focus();
    fireEvent.click(goals);
    await screen.findByRole("dialog", { name: "Goals" });
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Goals" })).toBeNull());
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Chats" }));
  });
});

describe("Settings, one section at a time (ADR 0074)", () => {
  it("opens on Accounts and draws only the chosen section", async () => {
    const spending = vi.fn(client().spending);
    const panel = await openSettings(client({ spending }), "Accounts");
    // Named on the page, beside Close, and never inside a section card (`.settings` styles those).
    expect(within(panel).getByRole("heading", { level: 2, name: "Settings" })).toBeTruthy();
    expect(within(panel).getByRole("tablist").closest(".settings")).toBeNull();
    expect(within(panel).getByRole("tab", { name: "Accounts" }).getAttribute("aria-selected")).toBe(
      "true",
    );
    expect(within(panel).getByRole("region", { name: "Accounts" })).toBeTruthy();
    // The other sections are not drawn, so they neither load nor make one long page.
    expect(within(panel).queryByRole("region", { name: "Code projects" })).toBeNull();
    expect(spending).not.toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole("tab", { name: "Code projects" }));
    expect(await within(panel).findByRole("region", { name: "Code projects" })).toBeTruthy();
    expect(within(panel).queryByRole("region", { name: "Accounts" })).toBeNull();
  });

  it("moves between tabs with the arrow keys, Home and End, wrapping at the ends", async () => {
    const panel = await openSettings(client(), "Accounts");
    const tab = (name: string) => within(panel).getByRole("tab", { name });
    const selected = () =>
      within(panel)
        .getAllByRole("tab")
        .filter((t) => t.getAttribute("aria-selected") === "true")
        .map((t) => t.textContent);
    fireEvent.keyDown(tab("Accounts"), { key: "ArrowRight" });
    expect(selected()).toEqual(["About you"]);
    expect(document.activeElement).toBe(tab("About you"));
    fireEvent.keyDown(tab("About you"), { key: "End" });
    expect(selected()).toEqual(["Playbooks"]);
    fireEvent.keyDown(tab("Playbooks"), { key: "ArrowRight" });
    expect(selected()).toEqual(["Accounts"]);
    fireEvent.keyDown(tab("Accounts"), { key: "ArrowLeft" });
    expect(selected()).toEqual(["Playbooks"]);
    fireEvent.keyDown(tab("Playbooks"), { key: "Home" });
    expect(selected()).toEqual(["Accounts"]);
    // Only the chosen tab is in the Tab order.
    expect(tab("Accounts").tabIndex).toBe(0);
    expect(tab("Spending").tabIndex).toBe(-1);
  });

  it("uses vertical arrow navigation when settings has room for a sidebar", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((media: string) => ({
        matches: media === "(min-width: 760px)",
        addEventListener: () => {},
        removeEventListener: () => {},
      })),
    );
    try {
      const panel = await openSettings(client(), "Accounts");
      expect(within(panel).getByRole("tablist").getAttribute("aria-orientation")).toBe("vertical");
      const accounts = within(panel).getByRole("tab", { name: "Accounts" });
      fireEvent.keyDown(accounts, { key: "ArrowDown" });
      const about = within(panel).getByRole("tab", { name: "About you" });
      expect(about.getAttribute("aria-selected")).toBe("true");
      expect(document.activeElement).toBe(about);
      fireEvent.keyDown(about, { key: "ArrowUp" });
      expect(accounts.getAttribute("aria-selected")).toBe("true");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("reopens on the tab last used, but Connect an account always lands on Accounts", async () => {
    const offline = [
      {
        name: "sonnet",
        provider: "anthropic",
        model: "claude-sonnet-5-5",
        tier: "balanced" as const,
        recommended: true,
        priced: true,
        note: null,
        available: false,
      },
    ];
    const panel = await openSettings(client({ brains: async () => offline }), "Spending");
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    fireEvent.click(await place("Settings"));
    const again = await screen.findByRole("dialog", { name: "Settings" });
    expect(within(again).getByRole("tab", { name: "Spending" }).getAttribute("aria-selected")).toBe(
      "true",
    );
    fireEvent.click(within(again).getByRole("button", { name: "Close" }));
    fireEvent.click(await screen.findByRole("button", { name: "Connect an account" }));
    const connect = await screen.findByRole("dialog", { name: "Settings" });
    expect(within(connect).getByRole("region", { name: "Accounts" })).toBeTruthy();
  });
});

describe("quiet hours in the web app (ADR 0071)", () => {
  it("shows the window, saves a new one, says why one is refused, and turns it off", async () => {
    const setQuiet = vi.fn(async (start: string, end: string) => {
      if (start === end)
        throw new Error("HTTP 422: Quiet hours need a start and an end that differ.");
      return { start, end, days: [], feed_only: [], held: 0 };
    });
    const quietOff = vi.fn(async () => ({
      start: null,
      end: null,
      days: [],
      feed_only: [],
      held: 0,
    }));
    const panel = await openSettings(
      client({
        quiet: vi.fn(async () => ({
          start: "23:00",
          end: "06:00",
          days: [],
          feed_only: [],
          held: 2,
        })),
        setQuiet,
        quietOff,
      }),
      "Quiet hours",
    );
    const quiet = within(panel).getByRole("region", { name: "Quiet hours" });
    await within(quiet).findByText(/Quiet 23:00-06:00.*2 waiting for the morning\./);
    const from = within(quiet).getByLabelText("From") as HTMLInputElement;
    expect(from.value).toBe("23:00");
    fireEvent.change(from, { target: { value: "22:00" } });
    fireEvent.click(within(quiet).getByRole("button", { name: "Save" }));
    await within(quiet).findByText(/^Quiet 22:00-06:00/);
    expect(setQuiet).toHaveBeenCalledWith("22:00", "06:00");
    fireEvent.change(within(quiet).getByLabelText("to"), { target: { value: "22:00" } });
    fireEvent.click(within(quiet).getByRole("button", { name: "Save" }));
    expect((await within(quiet).findByRole("alert")).textContent).toBe(
      "Quiet hours need a start and an end that differ.",
    );
    fireEvent.click(within(quiet).getByRole("button", { name: "Turn off" }));
    await within(quiet).findByText(/^No quiet hours/);
    expect(quietOff).toHaveBeenCalled();
  });

  it("toggles quiet days and Feed-only kinds, with words, and says why one is refused (ADR 0095)", async () => {
    const now = { start: null, end: null, days: ["sat"], feed_only: ["brief"], held: 0 };
    const setQuietDays = vi.fn(async (days: string[]) => ({ ...now, days }));
    const setQuietFeedOnly = vi.fn(async (kinds: string[]) => {
      if (kinds.includes("watch")) throw new Error("HTTP 422: Not today.");
      return { ...now, feed_only: kinds };
    });
    const panel = await openSettings(
      client({ quiet: vi.fn(async () => now), setQuietDays, setQuietFeedOnly }),
      "Quiet hours",
    );
    const quiet = within(panel).getByRole("region", { name: "Quiet hours" });
    const days = await within(quiet).findByRole("group", { name: "Quiet days" });
    const boxes = within(days).getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => b.getAttribute("aria-label") ?? b.labels?.[0]?.textContent)).toEqual([
      "Mon",
      "Tue",
      "Wed",
      "Thu",
      "Fri",
      "Sat",
      "Sun",
    ]);
    await waitFor(() =>
      expect((within(days).getByLabelText("Sat") as HTMLInputElement).checked).toBe(true),
    );
    expect((within(days).getByLabelText("Mon") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(within(days).getByLabelText("Sun"));
    await waitFor(() => expect(setQuietDays).toHaveBeenLastCalledWith(["sat", "sun"]));
    await waitFor(() =>
      expect((within(days).getByLabelText("Sun") as HTMLInputElement).checked).toBe(true),
    );
    fireEvent.click(within(days).getByLabelText("Sat"));
    await waitFor(() => expect(setQuietDays).toHaveBeenLastCalledWith(["sun"]));

    const kinds = within(quiet).getByRole("group", { name: "Feed only" });
    expect(within(kinds).getAllByRole("checkbox")).toHaveLength(6);
    expect((within(kinds).getByLabelText(/Your daily brief/) as HTMLInputElement).checked).toBe(
      true,
    );
    const watch = within(kinds).getByLabelText(/Watch reports/) as HTMLInputElement;
    expect(watch.checked).toBe(false);
    fireEvent.click(within(kinds).getByLabelText(/Helper results/));
    await waitFor(() => expect(setQuietFeedOnly).toHaveBeenLastCalledWith(["brief", "helper"]));
    fireEvent.click(watch);
    expect((await within(quiet).findByRole("alert")).textContent).toBe("Not today.");
    fireEvent.click(within(kinds).getByLabelText(/Your daily brief/));
    await waitFor(() => expect(setQuietFeedOnly).toHaveBeenLastCalledWith(["helper"]));
  });
});

const QUIET_OFF = { start: null, end: null, days: [], feed_only: [], held: 0 };
const PHONE_OFF = { on: false, server: "https://ntfy.sh", topic: null, subscribe: null };

describe("keeping sensitive topics out of memory in the web app (ADR 0089)", () => {
  it("shows the switch off, turns it on and off, and says when it can't be set", async () => {
    const setSensitiveTopics = vi.fn(async (on: boolean) => {
      if (on && setSensitiveTopics.mock.calls.length > 2) throw new Error("HTTP 500: broke");
      return { on, words: "" };
    });
    const panel = await openSettings(
      client({
        sensitiveTopics: vi.fn(async () => ({ on: false, words: "" })),
        setSensitiveTopics,
      }),
      "Memories",
    );
    const section = within(panel).getByRole("region", { name: "Sensitive topics" });
    const box = await within(section).findByRole<HTMLInputElement>("checkbox", {
      name: "Keep sensitive topics out of memory",
    });
    await waitFor(() => expect(box.disabled).toBe(false));
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    await waitFor(() => expect(box.checked).toBe(true));
    expect(setSensitiveTopics).toHaveBeenLastCalledWith(true);
    fireEvent.click(box);
    await waitFor(() => expect(box.checked).toBe(false));
    expect(setSensitiveTopics).toHaveBeenLastCalledWith(false);
    fireEvent.click(box);
    expect((await within(section).findByRole("alert")).textContent).toContain("broke");
    expect(box.checked).toBe(false);
  });
});

describe("quiet memories in the web app (ADR 0094)", () => {
  const KNEE = {
    id: 4,
    text: "Saw Dr. Lee about my knee.",
    kind: "fact" as const,
    about: null,
    said_by: "user" as const,
    happened_on: null,
    learned_at: "2026-11-20T10:00:00Z",
    chat: null,
    conversation_id: null,
    source: "you said, 20 Nov 2026",
    quiet: false,
  };

  it("lists memories, marks quiet ones, and the button turns one quiet or loud", async () => {
    const setMemoryQuiet = vi.fn(async (id: number, quiet: boolean) => ({ ...KNEE, id, quiet }));
    const sister = { ...KNEE, id: 5, text: "Priya is my sister.", quiet: true };
    const panel = await openSettings(
      client({
        memories: vi.fn(async () => ({ memories: [KNEE, sister], file: null })),
        setMemoryQuiet,
      }),
      "Memories",
    );
    const list = within(panel).getByRole("region", { name: "What Enzo remembers" });
    const knee = (await within(list).findByText("Saw Dr. Lee about my knee.")).closest("li");
    const priya = within(list).getByText("Priya is my sister.").closest("li");
    if (!knee || !priya) throw new Error("rows missing");
    expect(within(knee).queryByText("quiet")).toBeNull();
    expect(within(priya).getByText("quiet")).toBeTruthy();
    fireEvent.click(within(knee).getByRole("button", { name: "Don't bring up" }));
    await within(knee).findByText("quiet");
    expect(setMemoryQuiet).toHaveBeenLastCalledWith(4, true);
    fireEvent.click(within(priya).getByRole("button", { name: "May bring up" }));
    await waitFor(() => expect(within(priya).queryByText("quiet")).toBeNull());
    expect(setMemoryQuiet).toHaveBeenLastCalledWith(5, false);
  });
});

describe("phone pings in the web app (ADR 0083)", () => {
  it("turns pings on with the topic to subscribe to, tests them, refuses a bad server and turns them off", async () => {
    const phoneOn = vi.fn(async (server?: string) => {
      if (server?.startsWith("http://"))
        throw new Error("HTTP 422: An ntfy server is an https:// address.");
      const at = server ?? "https://ntfy.sh";
      return { on: true, server: at, topic: "t0p1c", subscribe: `${at}/t0p1c` };
    });
    const phoneTest = vi.fn(async () => true);
    const phoneOff = vi.fn(async () => PHONE_OFF);
    const panel = await openSettings(
      client({ phone: vi.fn(async () => PHONE_OFF), phoneOn, phoneTest, phoneOff }),
      "Phone",
    );
    const phone = within(panel).getByRole("region", { name: "Phone" });
    expect(within(phone).queryByText("t0p1c")).toBeNull();
    fireEvent.click(await within(phone).findByRole("button", { name: "Turn on" }));
    await within(phone).findByText("t0p1c");
    expect(phoneOn).toHaveBeenCalledWith(undefined);
    const link = within(phone).getByRole("link", { name: "Open the subscribe link" });
    expect(link.getAttribute("href")).toBe("https://ntfy.sh/t0p1c");
    fireEvent.click(within(phone).getByRole("button", { name: "Send a test ping" }));
    await within(phone).findByText(/^Test ping sent/);
    const server = within(phone).getByLabelText("Your own ntfy server (optional)");
    fireEvent.change(server, { target: { value: "http://ntfy.example.com" } });
    fireEvent.click(within(phone).getByRole("button", { name: "Save" }));
    expect((await within(phone).findByRole("alert")).textContent).toBe(
      "An ntfy server is an https:// address.",
    );
    fireEvent.click(within(phone).getByRole("button", { name: "Turn off" }));
    await within(phone).findByRole("button", { name: "Turn on" });
    expect(phoneOff).toHaveBeenCalled();
    expect(within(phone).queryByText("t0p1c")).toBeNull();
  });
});

describe("code projects in the web app (ADR 0041)", () => {
  it("lists the folders, adds one the user typed, and says why one is refused", async () => {
    const grantProject = vi.fn(async (folder: string) => {
      if (folder === "~") {
        throw new Error("/projects failed: HTTP 422: Enzo never works in your home folder.");
      }
      return { id: 2, name: "site", folder, path: "/home/me/code/site" };
    });
    const projects = vi.fn(async () => [APP]);
    const c = client({ projects, grantProject });
    const panel = await openSettings(c, "Code projects");
    const section = await within(panel).findByRole("region", { name: "Code projects" });
    expect(await within(section).findByText("~/code/app")).toBeTruthy();
    const input = within(section).getByLabelText("Project folder");
    fireEvent.change(input, { target: { value: "~" } });
    fireEvent.click(within(section).getByRole("button", { name: "Add" }));
    const refused = await within(section).findByRole("alert");
    expect(refused.textContent).toBe("Enzo never works in your home folder.");
    fireEvent.change(input, { target: { value: " ~/code/site " } });
    fireEvent.click(within(section).getByRole("button", { name: "Add" }));
    expect((await within(section).findByRole("status")).textContent).toContain(
      "Enzo may now work in ~/code/site.",
    );
    expect(grantProject).toHaveBeenLastCalledWith("~/code/site");
    await waitFor(() => expect(projects).toHaveBeenCalledTimes(3)); // reloaded after each
  });

  it("says which projects have their own notes Enzo follows (EZ-11)", async () => {
    const site = { id: 4, name: "site", folder: "~/code/site", path: "/x", notes: "CLAUDE.md" };
    const panel = await openSettings(
      client({ projects: vi.fn(async () => [APP, site]) }),
      "Code projects",
    );
    const section = await within(panel).findByRole("region", { name: "Code projects" });
    expect(await within(section).findByText("~/code/site · uses CLAUDE.md")).toBeTruthy();
    expect(within(section).getByText("~/code/app")).toBeTruthy();
  });

  it("removes a project by its number", async () => {
    const revokeProject = vi.fn(async () => APP);
    const c = client({ projects: vi.fn(async () => [APP]), revokeProject });
    const panel = await openSettings(c, "Code projects");
    fireEvent.click(await within(panel).findByRole("button", { name: "Remove ~/code/app" }));
    expect((await within(panel).findByRole("status")).textContent).toBe(
      "Enzo no longer works in ~/code/app.",
    );
    expect(revokeProject).toHaveBeenCalledWith(1);
  });
});

describe("the daily limit for images and videos (ADR 0045)", () => {
  it("shows today's spend against the limit; lowering it is done at once", async () => {
    const setMediaLimit = vi.fn(async (to: number | null) => ({ ...MEDIA, limit_usd: to }));
    const panel = await openSettings(client({ setMediaLimit }), "Images and videos");
    const section = await within(panel).findByRole("region", { name: "Images and videos" });
    expect((await within(section).findByText(/^Today:/)).textContent).toBe(
      "Today: $0.40 of your $2.00 daily limit (Enzo's default)",
    );
    fireEvent.change(within(section).getByLabelText("Daily limit in dollars"), {
      target: { value: "1" },
    });
    fireEvent.click(within(section).getByRole("button", { name: "Set limit" }));
    await waitFor(() => expect(setMediaLimit).toHaveBeenCalledWith(1));
    expect((await within(section).findByRole("status")).textContent).toBe(
      "Daily limit set to $1.00.",
    );
  });

  it("asks before raising the limit or turning it off, and Cancel changes nothing", async () => {
    const setMediaLimit = vi.fn(async (to: number | null) => ({ ...MEDIA, limit_usd: to }));
    const panel = await openSettings(client({ setMediaLimit }), "Images and videos");
    const section = await within(panel).findByRole("region", { name: "Images and videos" });
    fireEvent.change(await within(section).findByLabelText("Daily limit in dollars"), {
      target: { value: "$5" },
    });
    fireEvent.click(within(section).getByRole("button", { name: "Set limit" }));
    const ask = await within(section).findByRole("group", { name: "Spend more?" });
    expect(ask.textContent).toContain("Raise the daily limit to $5.00?");
    expect(setMediaLimit).not.toHaveBeenCalled();
    fireEvent.click(within(ask).getByRole("button", { name: "Raise it" }));
    await waitFor(() => expect(setMediaLimit).toHaveBeenCalledWith(5));
    fireEvent.click(await within(section).findByRole("button", { name: "No limit" }));
    const off = await within(section).findByRole("group", { name: "Spend more?" });
    fireEvent.click(within(off).getByRole("button", { name: "Cancel" }));
    expect(setMediaLimit).toHaveBeenCalledTimes(1);
    expect(within(section).queryByRole("group", { name: "Spend more?" })).toBeNull();
  });
});

describe("voice notes (ADR 0052)", () => {
  const ON = { ...VOICE_OFF, available: true, reason: null };

  /** A browser microphone: what MediaRecorder hands over when it stops. */
  class FakeRecorder {
    static made: FakeRecorder[] = [];
    state = "inactive";
    mimeType = "audio/webm;codecs=opus";
    ondataavailable: ((e: { data: Blob }) => void) | null = null;
    onstop: (() => void) | null = null;
    constructor(readonly stream: MediaStream) {
      FakeRecorder.made.push(this);
    }
    start() {
      this.state = "recording";
    }
    stop() {
      this.state = "inactive";
      this.ondataavailable?.({ data: new Blob(["webm-bytes"]) });
      this.onstop?.();
    }
  }

  function microphone(getUserMedia: () => Promise<MediaStream>) {
    FakeRecorder.made = [];
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: { getUserMedia: vi.fn(getUserMedia) },
    });
    return navigator.mediaDevices.getUserMedia as ReturnType<typeof vi.fn>;
  }

  function stream() {
    const track = { stop: vi.fn() };
    return { track, stream: { getTracks: () => [track] } as unknown as MediaStream };
  }

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("puts what was said in the message box to check, and sends nothing on its own", async () => {
    const mic = stream();
    microphone(async () => mic.stream);
    let finish: (text: string) => void = () => {};
    const transcribe = vi.fn(
      () =>
        new Promise<{ text: string; seconds: number; cost_usd: number; model: string }>(
          (resolve) => {
            finish = (text) => resolve({ text, seconds: 3, cost_usd: 0.000225, model: "m" });
          },
        ),
    );
    const send = vi.fn(() => events());
    render(<App client={client({ voice: vi.fn(async () => ON), transcribe, send })} />);
    const box = await screen.findByLabelText<HTMLTextAreaElement>("Message");
    fireEvent.change(box, { target: { value: "Remind me: " } });
    const button = await screen.findByRole("button", { name: "Voice note" });
    await waitFor(() =>
      expect(button.title).toBe("Speak a message: OpenAI turns it into text, $0.0045 a minute"),
    );
    fireEvent.click(button);
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await waitFor(() => expect(transcribe).toHaveBeenCalledTimes(1));
    const audio = (transcribe.mock.calls[0] as unknown as [Blob])[0];
    expect(audio.type).toBe("audio/webm;codecs=opus");
    expect(await audio.text()).toBe("webm-bytes");
    expect(mic.track.stop).toHaveBeenCalled();
    // While it turns into text, sending and another recording wait.
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Send" }).disabled).toBe(true);
    const working = screen.getByRole<HTMLButtonElement>("button", {
      name: "Turning the voice note into text",
    });
    expect(working.disabled).toBe(true);
    finish("Buy milk at six.");
    await waitFor(() => expect(box.value).toBe("Remind me: Buy milk at six."));
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Send" }).disabled).toBe(false);
    expect(send).not.toHaveBeenCalled();
  });

  it("puts the words in the chat that was open when the recording stopped", async () => {
    microphone(async () => stream().stream);
    let finish: () => void = () => {};
    const transcribe = vi.fn(
      () =>
        new Promise<{ text: string; seconds: number; cost_usd: number; model: string }>(
          (resolve) => {
            finish = () =>
              resolve({ text: "Call mum", seconds: 1, cost_usd: 0.000075, model: "m" });
          },
        ),
    );
    let n = 0;
    const createConversation = vi.fn(async () => ({
      id: n++ === 0 ? "c1" : "c2",
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(
      <App
        client={client({
          voice: vi.fn(async () => ON),
          transcribe,
          createConversation,
          conversation,
        })}
      />,
    );
    const box = () => screen.getByLabelText<HTMLTextAreaElement>("Message");
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await waitFor(() => expect(transcribe).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(createConversation).toHaveBeenCalledTimes(2));
    finish();
    await waitFor(() =>
      expect(screen.getByRole<HTMLButtonElement>("button", { name: "Voice note" }).disabled).toBe(
        false,
      ),
    );
    expect(box().value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c1"));
    await waitFor(() => expect(box().value).toBe("Call mum"));
  });

  it("says why when there is no key, asking again first, and never opens the microphone", async () => {
    const getUserMedia = microphone(async () => stream().stream);
    const voice = vi.fn(async () => VOICE_OFF);
    render(<App client={client({ voice })} />);
    const button = await screen.findByRole("button", { name: "Voice note" });
    await waitFor(() => expect(button.title).toBe(VOICE_OFF.reason));
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(VOICE_OFF.reason);
    expect(voice).toHaveBeenCalledTimes(2);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("starts once a key was connected after the app opened", async () => {
    microphone(async () => stream().stream);
    const voice = vi.fn().mockResolvedValueOnce(VOICE_OFF).mockResolvedValue(ON);
    render(<App client={client({ voice })} />);
    const button = await screen.findByRole("button", { name: "Voice note" });
    await waitFor(() => expect(button.title).toBe(VOICE_OFF.reason));
    fireEvent.click(button);
    expect(await screen.findByRole("button", { name: "Stop recording" })).toBeTruthy();
  });

  it("asks again before recording: a key disconnected since means no microphone", async () => {
    const getUserMedia = microphone(async () => stream().stream);
    const voice = vi.fn().mockResolvedValueOnce(ON).mockResolvedValue(VOICE_OFF);
    render(<App client={client({ voice })} />);
    const button = await screen.findByRole("button", { name: "Voice note" });
    await waitFor(() => expect(button.title).toContain("OpenAI turns it into text"));
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(VOICE_OFF.reason);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("words a refused microphone, a recording OpenAI refused, and one with no words", async () => {
    microphone(async () => {
      throw new DOMException("Permission denied", "NotAllowedError");
    });
    const transcribe = vi
      .fn()
      .mockRejectedValueOnce(
        new GatewayError(
          "/voice failed: HTTP 502: OpenAI did not accept the key: check it with /check.",
          502,
        ),
      )
      .mockResolvedValue({ text: "", seconds: 2, cost_usd: 0.00015, model: "m" });
    render(<App client={client({ voice: vi.fn(async () => ON), transcribe })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Enzo may not use the microphone: allow it in this site's settings in the browser.",
    );
    microphone(async () => stream().stream);
    fireEvent.click(screen.getByRole("button", { name: "Voice note" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toBe(
        "That voice note did not become text: OpenAI did not accept the key: check it with /check.",
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Voice note" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toBe("Enzo heard no words in that recording."),
    );
    expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe("");
  });

  it("stops on its own after ten minutes, so a forgotten microphone never runs on", async () => {
    const mic = stream();
    microphone(async () => mic.stream);
    const transcribe = vi.fn(async () => ({
      text: "Long",
      seconds: 600,
      cost_usd: 0.045,
      model: "m",
    }));
    render(<App client={client({ voice: vi.fn(async () => ON), transcribe })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    await screen.findByRole("button", { name: "Stop recording" });
    const began = Date.now();
    const now = vi.spyOn(Date, "now").mockReturnValue(began + MAX_MS - 1000);
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(transcribe).not.toHaveBeenCalled();
    now.mockReturnValue(began + MAX_MS + 1000);
    await waitFor(() => expect(transcribe).toHaveBeenCalledTimes(1));
    expect(mic.track.stop).toHaveBeenCalled();
  });

  it("records in development too, where React mounts each part twice (StrictMode)", async () => {
    microphone(async () => stream().stream);
    render(
      <StrictMode>
        <App client={client({ voice: vi.fn(async () => ON) })} />
      </StrictMode>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    expect(await screen.findByRole("button", { name: "Stop recording" })).toBeTruthy();
  });

  it("opens one microphone however fast the button is pressed again", async () => {
    const mic = stream();
    const getUserMedia = microphone(async () => mic.stream);
    const asked: ((s: typeof ON) => void)[] = [];
    const voice = vi.fn(() => new Promise<typeof ON>((resolve) => asked.push(resolve)));
    const answer = (s: typeof ON) => {
      for (const reply of asked.splice(0)) reply(s); // every question still open
    };
    render(<App client={client({ voice })} />);
    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "Voice note" });
    await waitFor(() => expect(voice).toHaveBeenCalledTimes(1)); // the status at start
    answer(ON);
    act(() => {
      button.click();
      button.click(); // before React draws the button busy
    });
    expect(button.disabled).toBe(true); // while it checks the key
    answer(ON);
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(FakeRecorder.made).toHaveLength(1);
    expect(mic.track.stop).toHaveBeenCalled();
  });

  it("never keeps a microphone that opens after the app closed", async () => {
    const mic = stream();
    let grant: () => void = () => {};
    microphone(() => new Promise<MediaStream>((resolve) => (grant = () => resolve(mic.stream))));
    const { unmount } = render(<App client={client({ voice: vi.fn(async () => ON) })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    await waitFor(() => expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalled());
    unmount(); // the browser was still asking for the microphone
    grant();
    await waitFor(() => expect(mic.track.stop).toHaveBeenCalled());
    expect(FakeRecorder.made).toEqual([]);
  });

  it("never asks for the microphone once the app closed while the key was checked", async () => {
    const getUserMedia = microphone(async () => stream().stream);
    const asked: ((s: typeof ON) => void)[] = [];
    const voice = vi.fn(() => new Promise<typeof ON>((resolve) => asked.push(resolve)));
    const { unmount } = render(<App client={client({ voice })} />);
    const button = await screen.findByRole("button", { name: "Voice note" });
    fireEvent.click(button);
    await waitFor(() => expect(voice).toHaveBeenCalledTimes(2));
    unmount();
    for (const reply of asked.splice(0)) reply(ON);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("lets the microphone go when the app closes mid-recording", async () => {
    const mic = stream();
    microphone(async () => mic.stream);
    const transcribe = vi.fn();
    const { unmount } = render(
      <App client={client({ voice: vi.fn(async () => ON), transcribe })} />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Voice note" }));
    await screen.findByRole("button", { name: "Stop recording" });
    unmount();
    expect(mic.track.stop).toHaveBeenCalled();
    expect(FakeRecorder.made[0]?.state).toBe("inactive");
    expect(transcribe).not.toHaveBeenCalled();
  });
});

describe("what Enzo spent across chats (spec §13, ADR 0055)", () => {
  it("shows totals, models, costly chats and days in this browser's zone", async () => {
    const complaints = vi.spyOn(console, "error");
    onTestFinished(() => {
      complaints.mockRestore();
    });
    const spending = vi.fn(async () => ({
      ...NO_SPENDING,
      today: { ...NOTHING, calls: 2, cost_usd: 0.12, input_tokens: 30_000, output_tokens: 4_100 },
      week: { ...NOTHING, calls: 5, cost_usd: 1.4, input_tokens: 200_000 },
      total: { ...NOTHING, calls: 9, cost_usd: 4.1, unpriced: 2, input_tokens: 900_000 },
      by_enzo: { ...NOTHING, calls: 3, cost_usd: 0.3 },
      per_model: [
        {
          model: "gpt-6.2-sol",
          provider: "openai",
          spend: {
            ...NOTHING,
            calls: 4,
            plan_calls: 4,
            plan_estimate_usd: 0.9,
            input_tokens: 5000,
          },
        },
      ],
      top_chats: [
        {
          id: "c1",
          title: "Plan the trip",
          by_enzo: false,
          deleted: false,
          temporary: false,
          chats: 1,
          spend: { ...NOTHING, calls: 2, cost_usd: 1.2 },
        },
        {
          id: "c2",
          title: "Price watch",
          by_enzo: true,
          deleted: false,
          temporary: false,
          chats: 1,
          spend: { ...NOTHING, calls: 3, cost_usd: 0.3 },
        },
        {
          id: "c3",
          title: null,
          by_enzo: false,
          deleted: true,
          temporary: false,
          chats: 1,
          spend: { ...NOTHING, calls: 1, unpriced: 1 },
        },
        {
          id: null, // several chats in one row: the gateway sends no id
          title: null, // the gateway never sends a temporary chat's name (ADR 0065)
          by_enzo: false,
          deleted: false,
          temporary: true,
          chats: 4,
          spend: { ...NOTHING, calls: 5, cost_usd: 0.05 },
        },
        {
          id: null,
          title: null,
          by_enzo: false,
          deleted: true,
          temporary: false,
          chats: 2,
          spend: { ...NOTHING, calls: 2, cost_usd: 0.02 },
        },
      ],
      per_day: [{ day: "2026-12-05", spend: { ...NOTHING, calls: 2, cost_usd: 0.12 } }],
    }));
    const panel = await openSettings(client({ spending }), "Spending");
    const section = await within(panel).findByRole("region", { name: "Spending" });
    const text = (await within(section).findByText("Chats that cost most")).closest(
      "section",
    )?.textContent;
    for (const part of [
      "Today$0.12 · 34.1k tokens",
      "Last 7 days$1.40 · 200k tokens",
      "Last 30 days$4.10 · 2 calls with no known price · 900k tokens",
      "On its own$0.30 (scheduled tasks, watches, helpers)",
      "gpt-6.2-solopenai · 4 calls on your ChatGPT plan (≈$0.90 on a key) · 5,000 tokens",
      "Plan the trip$1.20",
      "Price watch Enzo's own$0.30",
      "A deleted chat1 call with no known price",
      "4 temporary chats$0.05",
      "Deleted chats$0.02",
      "By day (last 7 days)Sat 5 Dec$0.12",
    ])
      expect(text).toContain(part);
    expect(spending).toHaveBeenCalledWith(Intl.DateTimeFormat().resolvedOptions().timeZone);
    // The deleted row and the temporary row both come without an id: React must still tell
    // them apart, or it may drop or mix them up.
    expect(complaints).not.toHaveBeenCalled();
  });

  it("an empty month says so; a failure says why", async () => {
    let panel = await openSettings(client(), "Spending");
    let section = await within(panel).findByRole("region", { name: "Spending" });
    expect((await within(section).findByText(/has not used a model/)).textContent).toBe(
      "Enzo has not used a model in the last 30 days.",
    );
    cleanup();
    const spending = vi.fn(async () => {
      throw new GatewayError("the ledger is unreachable", 500);
    });
    panel = await openSettings(client({ spending }), "Spending");
    section = await within(panel).findByRole("region", { name: "Spending" });
    expect((await within(section).findByRole("alert")).textContent).toContain(
      "Couldn't load what Enzo spent",
    );
  });
});

describe("Connectors", () => {
  it("asks before removing one, since its key goes with it", async () => {
    const notes = {
      name: "notes",
      label: "Notes",
      transport: "http" as const,
      where: "https://notes.example/mcp",
      has_key: true,
      sign_in: false,
      state: "working" as const,
      detail: null,
      tools: [{ name: "search_notes", title: "Find notes.", changes: false }],
    };
    const files = { ...notes, name: "files", transport: "stdio" as const, has_key: false };
    let saved = [notes, files];
    const removeConnector = vi.fn(async (name: string) => {
      saved = saved.filter((c) => c.name !== name);
    });
    const panel = await openSettings(
      client({ connectors: vi.fn(async () => saved), removeConnector }),
      "Connectors",
    );
    expect((await within(panel).findByText("notes")).closest("li")?.textContent).toContain(
      "1 tool",
    );
    fireEvent.click(within(panel).getByRole("button", { name: "Remove notes" }));
    const ask = within(panel).getByRole("group", { name: "Remove notes?" });
    expect(ask.textContent).toContain("Remove it and delete its key?");
    fireEvent.click(within(ask).getByRole("button", { name: "Keep" }));
    expect(removeConnector).not.toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole("button", { name: "Remove notes" }));
    fireEvent.click(
      within(within(panel).getByRole("group", { name: "Remove notes?" })).getByRole("button", {
        name: "Remove",
      }),
    );
    expect((await within(panel).findByRole("status")).textContent).toBe(
      "Removed notes: its tools and its key are gone.",
    );
    expect(removeConnector).toHaveBeenCalledWith("notes");
    // One without a key says nothing about a key.
    fireEvent.click(within(panel).getByRole("button", { name: "Remove files" }));
    const keyless = within(panel).getByRole("group", { name: "Remove files?" });
    expect(keyless.textContent).toContain("Remove it?");
    fireEvent.click(within(keyless).getByRole("button", { name: "Remove" }));
    await waitFor(() =>
      expect(within(panel).getByRole("status").textContent).toBe(
        "Removed files: its tools are gone.",
      ),
    );
  });

  it("cannot be kept once the removal has started", async () => {
    const notes = {
      name: "notes",
      label: "Notes",
      transport: "http" as const,
      where: "https://notes.example/mcp",
      has_key: true,
      sign_in: false,
      state: "working" as const,
      detail: null,
      tools: [],
    };
    let finish = () => {};
    const removeConnector = vi.fn(() => new Promise<void>((done) => (finish = done)));
    const panel = await openSettings(
      client({ connectors: vi.fn(async () => [notes]), removeConnector }),
      "Connectors",
    );
    fireEvent.click(await within(panel).findByRole("button", { name: "Remove notes" }));
    const ask = within(panel).getByRole("group", { name: "Remove notes?" });
    fireEvent.click(within(ask).getByRole("button", { name: "Remove" }));
    // The key is being deleted: "Keep" would only hide that, so it waits too.
    await waitFor(() =>
      expect(within(ask).getByRole("button", { name: "Keep" })).toHaveProperty("disabled", true),
    );
    finish();
    await within(panel).findByRole("status");
  });
});

describe("Settings when Enzo does not answer", () => {
  const down = () =>
    vi.fn(async () => {
      throw new GatewayError("/x failed: HTTP 502", 502);
    });

  it("Accounts says it couldn't load them, and stops saying it is loading", async () => {
    const panel = await openSettings(client({ connections: down() }), "Accounts");
    const section = within(panel).getByRole("region", { name: "Accounts" });
    expect((await within(section).findByRole("alert")).textContent).toBe(
      "Couldn't load your accounts: /x failed: HTTP 502",
    );
    expect(within(section).queryByText("Loading accounts…")).toBeNull();
  });

  it("Connectors and Memories say what they couldn't load, like every other tab", async () => {
    let panel = await openSettings(client({ connectors: down() }), "Connectors");
    expect((await within(panel).findByRole("alert")).textContent).toBe(
      "Couldn't load your connectors: /x failed: HTTP 502",
    );
    cleanup();
    panel = await openSettings(client({ importPrompt: down() }), "Memories");
    expect((await within(panel).findByRole("alert")).textContent).toBe(
      "Couldn't load the words to ask with: /x failed: HTTP 502",
    );
  });
});

describe("Ideas and the main chat (ADR 0059)", () => {
  const suggested: Idea = {
    ...IDEA,
    id: 5,
    text: "Make a playbook for “tally my receipts”",
    why: "You asked for this 3 times (before: Sun 2026-11-22).",
    source: "enzo",
  };

  it("keeps an idea open when its new chat can't be made", async () => {
    const closeIdea = vi.fn(async (id: number, status: "started" | "dismissed") => ({
      ...IDEA,
      id,
      status,
    }));
    let made = 0;
    const createConversation = vi.fn(async () => {
      if (++made > 1) throw new Error("offline"); // the first chat opens; the idea's fails
      return { id: "c-1", kind: "main" as const, title: null, brain: null };
    });
    render(
      <App
        client={client({
          ideas: async () => [IDEA],
          closeIdea,
          createConversation,
          conversation: async (id: string) => ({ id, kind: "main", title: null, brain: null }),
        })}
      />,
    );
    await screen.findByLabelText("Message");
    fireEvent.click(await place("Ideas"));
    const panel = await screen.findByRole("dialog", { name: "Ideas" });
    fireEvent.click(await within(panel).findByRole("button", { name: `Start: ${IDEA.text}` }));
    expect(
      await within(panel).findByText(
        "Couldn't open a new chat for it, so it stays here: try again.",
      ),
    ).toBeTruthy();
    expect(closeIdea).not.toHaveBeenCalled();
    expect(within(panel).getByText(IDEA.text)).toBeTruthy();
  });

  it("lists ideas with Enzo's reasons, keeps a typed one, and starting one fills a new chat's box", async () => {
    const closeIdea = vi.fn(async (id: number, status: "started" | "dismissed") => ({
      ...suggested,
      id,
      status,
    }));
    const addIdea = vi.fn(async (text: string) => ({ ...IDEA, id: 9, text }));
    let made = 0;
    const createConversation = vi.fn(async () => ({
      id: `c-${++made}`,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(
      <App
        client={client({
          ideas: async () => [suggested, IDEA],
          closeIdea,
          addIdea,
          createConversation,
          conversation: async (id: string) => ({ id, kind: "main", title: null, brain: null }),
        })}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "half-typed" } });
    fireEvent.click(await place("Ideas"));
    const panel = await screen.findByRole("dialog", { name: "Ideas" });
    expect(await within(panel).findByText("Make a playbook for “tally my receipts”")).toBeTruthy();
    expect(panel.textContent).toContain("Enzo's suggestion You asked for this 3 times");
    expect(panel.textContent).toContain("Yours · just now");

    fireEvent.change(within(panel).getByLabelText("A new idea"), {
      target: { value: "  Visit the glass museum " },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Keep" }));
    expect(await within(panel).findByText("Visit the glass museum")).toBeTruthy();
    expect(addIdea).toHaveBeenCalledWith("Visit the glass museum");

    fireEvent.click(within(panel).getByRole("button", { name: "Dismiss: Learn the cello" }));
    await waitFor(() => expect(closeIdea).toHaveBeenCalledWith(1, "dismissed"));
    await waitFor(() => expect(within(panel).queryByText("Learn the cello")).toBeNull());

    fireEvent.click(
      within(panel).getByRole("button", { name: "Start: Make a playbook for “tally my receipts”" }),
    );
    await waitFor(() => expect(closeIdea).toHaveBeenCalledWith(5, "started"));
    expect(screen.queryByRole("dialog", { name: "Ideas" })).toBeNull();
    await waitFor(() =>
      expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe(
        "Make a playbook for “tally my receipts”",
      ),
    );
    expect(createConversation).toHaveBeenCalled(); // a new chat, with nothing sent yet
    // The words are ready to send: the message box keeps focus when the panel closes.
    expect(document.activeElement).toBe(screen.getByLabelText("Message"));
    // The chat left behind kept its own half-typed words: Back finds them.
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() =>
      expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe("half-typed"),
    );
  });

  it("starting an idea from a chat with nothing in it leaves no way Back to that blank chat", async () => {
    let made = 0;
    const createConversation = vi.fn(async () => ({
      id: `c-${++made}`,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(<App client={client({ ideas: async () => [IDEA], createConversation })} />);
    await screen.findByRole("region", { name: "Welcome" });
    fireEvent.click(await place("Ideas"));
    const panel = await screen.findByRole("dialog", { name: "Ideas" });
    fireEvent.click(await within(panel).findByRole("button", { name: `Start: ${IDEA.text}` }));
    await waitFor(() =>
      expect(screen.getByLabelText<HTMLTextAreaElement>("Message").value).toBe(IDEA.text),
    );
    expect(screen.queryByRole("button", { name: "Back to the previous chat" })).toBeNull();
  });

  it("says why an idea was refused", async () => {
    const addIdea = vi.fn(async () => {
      throw new GatewayError("HTTP 422: not kept: it looks like a password or code", 422);
    });
    render(<App client={client({ addIdea })} />);
    fireEvent.click(await place("Ideas"));
    const panel = await screen.findByRole("dialog", { name: "Ideas" });
    expect(await within(panel).findByText(/No ideas yet/)).toBeTruthy();
    fireEvent.change(within(panel).getByLabelText("A new idea"), {
      target: { value: "my password is hunter2" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Keep" }));
    expect((await within(panel).findByRole("alert")).textContent).toBe(
      "Couldn't keep it: not kept: it looks like a password or code",
    );
  });

  it("forks this chat from a picked message and opens the fork (EZ-13)", async () => {
    const trip: StoredMessage[] = [
      { role: "user", parts: [{ type: "text", text: "Plan a trip to Lisbon" }] },
      { role: "assistant", parts: [{ type: "text", text: "Three days." }] },
      { role: "user", parts: [{ type: "text", text: "Make it cheaper" }] },
      { role: "assistant", parts: [{ type: "text", text: "Hostels." }] },
    ];
    const messages = vi.fn(async (_id: string) => trip);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: id === "forked" ? "Plan a trip to Lisbon (fork)" : "Plan a trip to Lisbon",
      brain: null,
    }));
    const forkConversation = vi
      .fn()
      .mockRejectedValueOnce(
        new GatewayError("HTTP 409: Enzo is still working in this chat. Stop it, or wait.", 409),
      )
      .mockResolvedValue({ id: "forked", title: "Plan a trip to Lisbon (fork)" });
    render(<App client={client({ messages, conversation, forkConversation })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Fork this chat" }));
    const panel = await screen.findByRole("heading", { name: "Fork this chat" });
    const items = await within(panel.parentElement as HTMLElement).findAllByRole("listitem");
    // Newest first: forking from it copies the whole chat.
    expect(items.map((i) => i.textContent)).toEqual([
      "Make it cheaperThe whole chatFork from here",
      "Plan a trip to LisbonFork from here",
    ]);
    const older = screen.getByRole("button", { name: "Fork from: Plan a trip to Lisbon" });
    fireEvent.click(older);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't fork it: Enzo is still working in this chat. Stop it, or wait.",
    );
    fireEvent.click(older);
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("forked"));
    expect(forkConversation).toHaveBeenLastCalledWith("c1", 1);
    // Back returns to the original.
    expect(screen.queryByRole("heading", { name: "Fork this chat" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back to the previous chat" }));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c1"));
  });

  it("exports the chat as Markdown: saved, kept in the Library and downloaded (EZ-03)", async () => {
    const exportConversation = vi
      .fn()
      .mockRejectedValueOnce(new GatewayError("HTTP 409: This chat has nothing in it yet.", 409))
      .mockResolvedValue({
        path: "Exports/Trip 2026-12-07.md",
        name: "Trip 2026-12-07.md",
        location: "~/Enzo/Exports/Trip 2026-12-07.md",
        bytes: 2048,
        media_type: "text/markdown",
      });
    const file = vi.fn(async () => new Blob(["# Trip"]));
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:trip", revokeObjectURL: vi.fn() }),
    );
    render(<App client={client({ exportConversation, file })} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const button = await screen.findByRole("button", { name: "Export this chat" });
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't export this chat: This chat has nothing in it yet.",
    );
    expect(clicked).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect((await screen.findByRole("status", { name: "" }, { timeout: 2000 })).textContent).toBe(
      "Saved this chat as ~/Enzo/Exports/Trip 2026-12-07.md, and kept it in the Library.",
    );
    expect(exportConversation).toHaveBeenLastCalledWith(
      "c1",
      Intl.DateTimeFormat().resolvedOptions().timeZone,
    );
    expect(file).toHaveBeenCalledWith("Exports/Trip 2026-12-07.md");
    expect(clicked).toHaveBeenCalledTimes(1);
    clicked.mockRestore();
    vi.unstubAllGlobals();
  });

  it("opens the main chat from the top bar", async () => {
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: "Main chat",
      brain: null,
    }));
    const mainChat = vi.fn(async () => "main-chat");
    render(<App client={client({ conversation, mainChat })} />);
    fireEvent.click(await place("Main chat"));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("main-chat"));
    expect(mainChat).toHaveBeenCalledOnce();
  });
});

describe("the front page of an empty chat (ADR 0067 #11)", () => {
  const at = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
  const away: FeedItem = {
    kind: "reminder",
    outcome: "delivered",
    task: null,
    text: "Water the plants",
    late: false,
    due: "Thu 09:00",
    at: at(120),
    conversation_id: "c-home",
    chat_title: "Home",
    chat_id: null,
    needs_you: false,
    new: true,
  };
  const needs: FeedItem = {
    ...away,
    kind: "task",
    outcome: "needs_approval",
    task: "Send the invoices",
    text: "",
    conversation_id: "c-work",
    chat_title: "Work",
    chat_id: "c-run",
    needs_you: true,
  };
  /** The run's own chat still holds its card ("c-run"); every other chat holds none. */
  const asking = (id: string) => ({
    id,
    kind: "main" as const,
    title: null,
    brain: null,
    pending_approvals:
      id === "c-run"
        ? [
            {
              id: "appr_1",
              tool: "send_email",
              summary: "Send the invoices",
              detail: null,
              arguments: {},
              privacy: [],
            },
          ]
        : [],
  });
  const day = {
    brief: vi.fn(async () => ({ headline: "Mon 7 Dec: 3 events.", text: "- **10:30** Review" })),
    feed: vi.fn(async () => ({ items: [needs, away], unread: 2, seen_at: null })),
    scheduled: vi.fn(async () => [
      {
        id: 1,
        kind: "reminder" as const,
        text: "Pay rent",
        next_at: at(-60),
        next: "Fri 11 Dec 09:00",
        schedule: "once",
        timezone: "UTC",
        repeat: "once" as const,
        ends_on: null,
        runs: 0,
        stop_when: null,
        conversation_id: null,
        chat_id: null,
      },
    ]),
    goals: vi.fn(async () => ({
      file: null,
      goals: [
        {
          id: 3,
          title: "Renew my passport",
          status: "open" as const,
          due_on: null,
          due: "Tue 15 Dec 2026",
          folder: null,
          created_at: at(900),
          closed_at: null,
          chat: null,
          conversation_id: null,
          steps: [
            { number: 1, text: "Photo", done: true, done_at: at(60), evidence: null },
            { number: 2, text: "Form", done: false, done_at: null, evidence: null },
          ],
          check_ins: [],
          closing: null,
        },
      ],
    })),
    ideas: vi.fn(async () => [{ ...IDEA, text: "Learn the cello" }]),
  };

  it("shows the day: the brief, what waits, what happened, what's next and the desk", async () => {
    const conversation = vi.fn(async (id: string) => asking(id));
    const feedSeen = vi.fn(async () => ({ items: [], unread: 0, seen_at: null }));
    render(<App client={client({ ...day, conversation, feedSeen })} />);
    const brief = await screen.findByRole("region", { name: "Your brief" });
    expect(within(brief).getByText("Mon 7 Dec: 3 events.")).toBeTruthy();
    // Across the page, and never the class that hides words on a narrow screen.
    expect(brief.classList.contains("full")).toBe(true);
    expect(brief.classList.contains("wide")).toBe(false);
    const waits = await screen.findByRole("region", { name: "Waiting on you" });
    expect(waits.textContent).toContain("Send the invoices");
    expect(waits.textContent).not.toContain("Water the plants");
    const meanwhile = screen.getByRole("region", { name: "While you were away" });
    expect(meanwhile.textContent).toContain("Water the plants");
    expect(meanwhile.textContent).toContain("in “Home”");
    expect(meanwhile.textContent).not.toContain("Send the invoices");
    expect(screen.getByRole("region", { name: "Coming up" }).textContent).toContain(
      "Fri 11 Dec 09:00Pay rent",
    );
    const desk = await screen.findByRole("region", { name: "On your desk" });
    expect(desk.textContent).toContain("Renew my passport · 1 of 2 steps · by Tue 15 Dec 2026");
    // An idea goes into the message box, to read and send; nothing is sent, nothing typed is lost.
    const box = screen.getByLabelText("Message") as HTMLTextAreaElement;
    fireEvent.click(within(desk).getByRole("button", { name: "Learn the cello" }));
    expect(box.value).toBe("Learn the cello");
    fireEvent.change(box, { target: { value: "Remind me to call mum" } });
    fireEvent.click(within(desk).getByRole("button", { name: "Learn the cello" }));
    expect(box.value).toBe("Remind me to call mum\n\nLearn the cello");
    // Looking at the front page is not looking at the feed: nothing is marked seen.
    expect(feedSeen).not.toHaveBeenCalled();
    fireEvent.click(within(meanwhile).getByRole("button", { name: "Reminder: Water the plants" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-home"));
  });

  it("keeps every report when two arrive at the same moment with the same words", async () => {
    // Two chats each set "Stretch your legs" for 01:02: both are delivered in one tick, so the
    // time and the words alike; only the chat tells them apart.
    const same = { ...away, at: at(5), text: "Stretch your legs" };
    const first = { ...same, conversation_id: "c-one", chat_title: "One" };
    const second = { ...same, conversation_id: "c-two", chat_title: "Two" };
    const later = { ...away, at: at(1), text: "Drink water" };
    const feed = vi
      .fn()
      .mockResolvedValueOnce({ items: [first, second], unread: 2, seen_at: null })
      .mockResolvedValue({ items: [later, second, first], unread: 3, seen_at: null });
    const props = { onOpenChat: () => {}, onWrite: () => {} };
    const home = client({ ...day, feed }) as unknown as HomeClient;
    const { rerender } = render(<FrontPage client={home} {...props} />);
    const rows = async (n: number) => {
      const meanwhile = await screen.findByRole("region", { name: "While you were away" });
      await waitFor(() => expect(within(meanwhile).getAllByRole("listitem").length).toBe(n));
      return meanwhile.textContent ?? "";
    };
    expect(await rows(2)).toMatch(/in “One”.*in “Two”/);
    rerender(<FrontPage client={home} {...props} fresh={1} />);
    expect(await rows(3)).toMatch(/Drink water.*in “Two”.*in “One”/);
  });

  it("puts under Waiting on you only what still waits, and opens the chat with its card", async () => {
    const conversation = vi.fn(async (id: string) => asking(id));
    const answered = { ...needs, text: "", task: "Pay the plumber", chat_id: "c-paid", at: at(30) };
    const feed = vi.fn(async () => ({ items: [needs, answered], unread: 0, seen_at: null }));
    render(<App client={client({ ...day, feed, conversation })} />);
    const waits = await screen.findByRole("region", { name: "Waiting on you" });
    expect(waits.textContent).toContain("Send the invoices");
    expect(waits.textContent).not.toContain("Pay the plumber");
    // Answered: it is history now.
    const meanwhile = screen.getByRole("region", { name: "While you were away" });
    expect(meanwhile.textContent).toContain("Pay the plumber");
    conversation.mockClear();
    fireEvent.click(within(waits).getByRole("button", { name: /Send the invoices/ }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-run"));
    expect(conversation).not.toHaveBeenCalledWith("c-work");
  });

  it("uses the feed’s live approval state without loading conversations", async () => {
    const conversation = vi.fn(async (id: string) => asking(id));
    const feed = vi
      .fn(async () => ({ items: [{ ...needs, card_open: false }], unread: 0, seen_at: null }))
      .mockResolvedValueOnce({ items: [{ ...needs, card_open: true }], unread: 0, seen_at: null });
    const home = client({ ...day, feed, conversation });
    const props = { onOpenChat: vi.fn(), onWrite: vi.fn() };
    const { rerender } = render(<FrontPage client={home} {...props} />);
    const waits = await screen.findByRole("region", { name: "Waiting on you" });
    expect(waits.textContent).toContain("Send the invoices");
    expect(conversation).not.toHaveBeenCalled();

    rerender(<FrontPage client={home} {...props} fresh={1} />);
    const history = await screen.findByRole("region", { name: "While you were away" });
    expect(history.textContent).toContain("Send the invoices");
    expect(screen.queryByRole("region", { name: "Waiting on you" })).toBeNull();
    expect(conversation).not.toHaveBeenCalled();
  });

  it("shows the brief's headline once, and says where to connect on the web, not a terminal command", async () => {
    const brief = vi.fn(async () => ({
      headline: "Mon 14 Dec: nothing on record.",
      // As the gateway sends it: the headline, then the sections (the chat shows it whole).
      text:
        "Mon 14 Dec: nothing on record.\n\nNot included\n" +
        "- Calendar: Google Calendar is not connected (or this access was not granted): /login google\n" +
        "- Pull requests: GitHub is not connected (or this access was not granted): /login github",
    }));
    render(<App client={client({ brief })} />);
    const card = await screen.findByRole("region", { name: "Your brief" });
    expect(card.textContent?.split("Mon 14 Dec: nothing on record.").length).toBe(2); // once
    expect(card.textContent).toContain("Not included");
    expect(card.textContent).toContain(
      "Calendar: Google Calendar is not connected (or this access was not granted): connect Google in Settings",
    );
    expect(card.textContent).toContain(
      "Pull requests: GitHub is not connected (or this access was not granted): connect GitHub in Settings",
    );
    expect(card.textContent).not.toContain("/login");
  });

  it("rewrites only the brief's own hints, never words from an email or a reminder", async () => {
    const brief = vi.fn(async () => ({
      headline: "Mon 14 Dec: 1 unread email.",
      text:
        "Mon 14 Dec: 1 unread email.\n\nUnread email\n" +
        "- Ana: Setup: /login google read\n\nDue today\n" +
        "- Ask why it says: /login github\n\nNot included\n" +
        "- Calendar: Google Calendar is not connected (or this access was not granted): /login google",
    }));
    render(<App client={client({ brief })} />);
    const card = await screen.findByRole("region", { name: "Your brief" });
    expect(card.textContent).toContain("Ana: Setup: /login google read");
    expect(card.textContent).toContain("Ask why it says: /login github");
    expect(card.textContent).toContain("not granted): connect Google in Settings");
  });

  it("reads the desk again when a panel closes: an idea dismissed there is gone from the front page", async () => {
    let open = [IDEA];
    const closeIdea = vi.fn(async (id: number, status: "started" | "dismissed") => {
      open = open.filter((idea) => idea.id !== id);
      return { ...IDEA, id, status };
    });
    render(<App client={client({ ideas: vi.fn(async () => open), closeIdea })} />);
    const desk = await screen.findByRole("region", { name: "On your desk" });
    expect(await within(desk).findByText("Learn the cello")).toBeTruthy();
    fireEvent.click(await place("Ideas"));
    const panel = await screen.findByRole("dialog", { name: "Ideas" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Dismiss: Learn the cello" }));
    await waitFor(() => expect(closeIdea).toHaveBeenCalledWith(1, "dismissed"));
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "On your desk" })?.textContent ?? "",
      ).not.toContain("Learn the cello"),
    );
  });

  it("names smart routing in a word a phone's header shows whole, and says what it does", async () => {
    render(<App client={client()} />);
    const menu = (await screen.findByRole("combobox", { name: "Model" })) as HTMLSelectElement;
    expect(menu.selectedOptions[0]?.textContent).toBe("Auto");
    expect(menu.title).toBe("Auto: smart routing across your connected accounts");
  });

  it("starts from a suggestion: a full ask, or one that ends in … and waits to be finished", async () => {
    render(<App client={client()} />);
    const box = (await screen.findByLabelText("Message")) as HTMLTextAreaElement;
    const pick = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
    pick("List my open pull requests in…");
    expect(box.value).toBe("List my open pull requests in ");
    pick("Summarize an article…");
    expect(box.value).toBe("Summarize this article: ");
    pick("What's in the news today?");
    expect(box.value).toBe("What's in the news today?");
    // Never a label cut off mid-sentence, as the half-asks once read.
    expect(screen.queryByRole("button", { name: /:$| in$/ })).toBeNull();
  });

  it("leaves out a part that fails or is empty, and never shows over a conversation", async () => {
    // The default client has no brief (it fails) and nothing in the feed or on the desk.
    render(<App client={client({ feed: day.feed })} />);
    expect(await screen.findByRole("region", { name: "While you were away" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Your brief" })).toBeNull();
    expect(screen.queryByRole("region", { name: "On your desk" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Coming up" })).toBeNull();
    const send = vi.fn(() => events({ type: "text", text: "Hi." }, { ...DONE, text: "Hi." }));
    cleanup();
    render(<App client={client({ feed: day.feed, send })} />);
    await screen.findByRole("region", { name: "While you were away" });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Hi.");
    expect(screen.queryByRole("region", { name: "While you were away" })).toBeNull();
  });
});

describe("the Workbench on a wide window (ADR 0067 #11)", () => {
  const wide = (matches: boolean) =>
    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => ({ matches, addEventListener: () => {}, removeEventListener: () => {} })),
    );
  afterEach(() => vi.unstubAllGlobals());
  const at = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
  const chats = [
    {
      id: "c-main",
      title: null,
      brain: null,
      created_at: at(900),
      last_active: at(40),
      messages: 9,
      pinned: true,
    },
    {
      id: "c-trip",
      title: "Trip to Lisbon",
      brain: null,
      created_at: at(900),
      last_active: at(600),
      messages: 4,
    },
  ];

  it("lists the chats on the left and the places the top bar holds elsewhere", async () => {
    wide(true);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const feed = vi.fn(async () => ({ items: [], unread: 3, seen_at: null }));
    render(
      <App client={client({ conversations: vi.fn(async () => chats), conversation, feed })} />,
    );
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    expect(await within(rail).findByRole("button", { name: "Main chat" })).toBeTruthy();
    expect(within(rail).getByRole("button", { name: "Trip to Lisbon" })).toBeTruthy();
    // Each place once: in the rail, not again in the top bar.
    expect(screen.getAllByRole("button", { name: "Library" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "New chat" })).toBeTruthy();
    fireEvent.click(await within(rail).findByRole("button", { name: "Feed, 3 new" }));
    expect(await screen.findByRole("dialog", { name: "Feed" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.click(within(rail).getByRole("button", { name: "Trip to Lisbon" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-trip"));
  });

  it("finds a chat by what was said in it, shows the line, and opens it (EZ-10)", async () => {
    wide(true);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const searchConversations = vi.fn(async (q: string) =>
      q === "lock code"
        ? {
            by_meaning: true,
            results: [
              {
                id: "c-bike",
                title: "Bike lock",
                when: at(60 * 24 * 3),
                line: "Enzo: It is 4417.",
              },
            ],
          }
        : { results: [], by_meaning: false },
    );
    render(
      <App
        client={client({
          conversations: vi.fn(async () => chats),
          conversation,
          searchConversations,
        })}
      />,
    );
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    const box = within(rail).getByRole("searchbox", { name: "Search chats" });
    fireEvent.change(box, { target: { value: "lock code" } });
    const found = await within(rail).findByRole("list", { name: "Chats found" });
    // The search replaces the list while there are words in the box.
    expect(within(rail).queryByRole("button", { name: "Trip to Lisbon" })).toBeNull();
    expect(searchConversations).toHaveBeenCalledTimes(1); // typing pauses before it searches
    const hit = within(found).getByRole("button", { name: /Bike lock/ });
    expect(hit.textContent).toContain("Enzo: It is 4417.");
    expect(hit.textContent).toContain("3d");
    fireEvent.click(hit);
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-bike"));
    expect((box as HTMLInputElement).value).toBe("");
    expect(await within(rail).findByRole("button", { name: "Trip to Lisbon" })).toBeTruthy();

    fireEvent.change(box, { target: { value: "ferry" } });
    expect(await within(rail).findByText(/No chat matches\./)).toBeTruthy();
    expect(within(rail).getByText(/Searched by words only/)).toBeTruthy();
    fireEvent.keyDown(box, { key: "Escape" });
    expect((box as HTMLInputElement).value).toBe("");
  });

  it("lists a file edited in a later reply once on the board", async () => {
    wide(true);
    const plan = (bytes: number) => ({
      path: "Trips/plan.md",
      name: "plan.md",
      location: "~/Enzo/Trips/plan.md",
      bytes,
      media_type: "text/markdown",
    });
    let n = 0;
    const send = vi.fn(() => {
      n += 1;
      return events({ ...DONE, text: `Version ${n}.`, files: [plan(n * 100)] });
    });
    render(<App client={client({ send })} />);
    // Nothing waits, runs or was made yet: the board gives its column to the chat.
    expect(await screen.findByLabelText("Message")).toBeTruthy();
    expect(screen.queryByRole("complementary", { name: "This chat" })).toBeNull();
    for (const words of ["make a plan", "revise it"]) {
      fireEvent.change(screen.getByLabelText("Message"), { target: { value: words } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText(`Version ${n}.`)).toBeTruthy();
    }
    const board = await screen.findByRole("complementary", { name: "This chat" });
    // Each reply keeps its own card in the chat; the board has the file once.
    expect(screen.getAllByRole("button", { name: "Save plan.md" }).length).toBeGreaterThan(1);
    expect(within(board).getAllByRole("button", { name: "Save plan.md" })).toHaveLength(1);
  });

  it("opens a reminder's own chat from Running, and says which one is this chat's", async () => {
    wide(true);
    const due = {
      kind: "reminder" as const,
      text: "Stretch your legs",
      next_at: at(-1),
      next: "Tue 15 Dec 01:02",
      schedule: "once",
      timezone: "UTC",
      repeat: "once" as const,
      ends_on: null,
      runs: 0,
      stop_when: null,
      chat_id: null,
    };
    // The same words set in this chat and in another: only the place tells them apart.
    const scheduled = vi.fn(async () => [
      { ...due, id: 1, conversation_id: "c1" },
      { ...due, id: 2, conversation_id: "c-other" },
      // A task runs in a chat of its own: that is where its runs can be read.
      {
        ...due,
        id: 3,
        kind: "task" as const,
        text: "Check the fares",
        conversation_id: "c1",
        chat_id: "c-task",
      },
    ]);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(<App client={client({ scheduled, conversation })} />);
    const board = await screen.findByRole("complementary", { name: "This chat" });
    const running = within(board).getByRole("region", { name: "Running" });
    await waitFor(() => expect(within(running).getAllByRole("listitem")).toHaveLength(3));
    const [here, other] = within(running).getAllByRole("listitem");
    expect(here?.textContent).toContain("this chat");
    expect(within(here as HTMLElement).queryByRole("button")).toBeNull();
    fireEvent.click(
      within(other as HTMLElement).getByRole("button", { name: "Stretch your legs" }),
    );
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c-other"));
    fireEvent.click(await within(board).findByRole("button", { name: "Check the fares" }));
    await waitFor(() => expect(conversation).toHaveBeenLastCalledWith("c-task"));
  });

  it("keeps Running's links to other chats shut while this chat works, as the rail does", async () => {
    wide(true);
    const scheduled = vi.fn(async () => [
      {
        id: 2,
        kind: "reminder" as const,
        text: "Stretch your legs",
        next_at: at(-1),
        next: "Tue 15 Dec 01:02",
        schedule: "once",
        timezone: "UTC",
        repeat: "once" as const,
        ends_on: null,
        runs: 0,
        stop_when: null,
        conversation_id: "c-other",
        chat_id: null,
      },
    ]);
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    // A reply that is still being written (a browser task, say): leaving would hide its Stop.
    const send = vi.fn(async function* () {
      await gate;
      yield* events({ ...DONE, text: "Done." });
    });
    const helpers = vi.fn(async () => [
      {
        id: 5,
        title: "Compare kettles",
        status: "working" as const,
        depth: 1,
        chat_id: "c-helper",
        parent_id: null,
        conversation_id: null,
        coordinator_id: null,
        created_at: at(2),
        finished_at: null,
        steps: 3,
        calls: 0,
        cost_usd: null,
        plan: false,
        waiting: null,
      },
    ]);
    render(<App client={client({ scheduled, send, helpers })} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "buy it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const board = await screen.findByRole("complementary", { name: "This chat" });
    const link = await within(board).findByRole<HTMLButtonElement>("button", {
      name: "Stretch your legs",
    });
    const helper = within(board).getByRole<HTMLButtonElement>("button", {
      name: "Compare kettles",
    });
    await waitFor(() => expect(link.disabled).toBe(true));
    expect(helper.disabled).toBe(true);
    release();
    expect(await screen.findByText("Done.")).toBeTruthy();
    await waitFor(() => expect(link.disabled).toBe(false));
    expect(helper.disabled).toBe(false);
  });

  it("shows on the right what waits in this chat, what runs and the files it made", async () => {
    wide(true);
    const helpers = vi.fn(async () => [
      {
        id: 5,
        title: "Compare kettles",
        status: "working" as const,
        depth: 1,
        chat_id: "c-helper",
        parent_id: null,
        conversation_id: null,
        coordinator_id: null,
        created_at: at(2),
        finished_at: null,
        steps: 3,
        calls: 0,
        cost_usd: null,
        plan: false,
        waiting: null,
      },
      {
        id: 6,
        title: "Old one",
        status: "done" as const,
        depth: 1,
        chat_id: null,
        parent_id: null,
        conversation_id: null,
        coordinator_id: null,
        created_at: at(90),
        finished_at: at(80),
        steps: 9,
        calls: 0,
        cost_usd: null,
        plan: false,
        waiting: null,
      },
    ]);
    const send = vi.fn(() =>
      events(
        {
          type: "approval_needed",
          id: "appr_9",
          tool: "send_email",
          summary: "Email bob@example.com",
          detail: "To: bob@example.com\nhi",
          arguments: { to: "bob@example.com" },
          privacy: [],
        },
        { ...DONE, stop: "approval_pending", text: "" },
      ),
    );
    const sessionApprovals = vi.fn(async () => [
      { id: "r1", words: "pytest in ~/code/calc", since: at(5) },
    ]);
    render(<App client={client({ helpers, send, sessionApprovals })} />);
    const board = await screen.findByRole("complementary", { name: "This chat" });
    const running = within(board).getByRole("region", { name: "Running" });
    expect(await within(running).findByRole("button", { name: "Compare kettles" })).toBeTruthy();
    expect(running.textContent).not.toContain("Old one");
    expect(within(board).getByRole("region", { name: "Waiting on you" }).textContent).toContain(
      "Nothing.",
    );
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "email bob" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(
      await within(board).findByRole("button", { name: "1 approval in this chat" }),
    ).toBeTruthy();
    // What was approved for this session sits on the board, once.
    expect(await within(board).findByText("pytest in ~/code/calc")).toBeTruthy();
    expect(screen.getAllByRole("region", { name: "Approved for this session" })).toHaveLength(1);
  });

  it("keeps the chats in a drawer on a narrow window, closed after a pick", async () => {
    wide(false);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    render(<App client={client({ conversations: vi.fn(async () => chats), conversation })} />);
    const menu = await screen.findByRole("button", { name: "Chats" });
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();
    expect(screen.queryByRole("complementary", { name: "This chat" })).toBeNull();
    // No row of unlabeled icons: the places are in the drawer, by name.
    expect(screen.queryByRole("button", { name: "Library" })).toBeNull();
    fireEvent.click(menu);
    const drawer = await screen.findByRole("navigation", { name: "Chats and places" });
    fireEvent.click(await within(drawer).findByRole("button", { name: "Trip to Lisbon" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-trip"));
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();
    fireEvent.click(menu);
    fireEvent.click(
      (await screen.findAllByRole("button", { name: "Close chats" }))[0] as HTMLElement,
    );
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();
  });

  it("closes the narrow drawer on a pick of the chat already open, from the list or a search", async () => {
    wide(false);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const searchConversations = vi.fn(async () => ({
      results: [{ id: "c-trip", title: "Trip to Lisbon", when: at(60), line: "You: ferry times" }],
      by_meaning: false,
    }));
    render(
      <App
        client={client({
          conversations: vi.fn(async () => chats),
          conversation,
          searchConversations,
        })}
      />,
    );
    const menu = await screen.findByRole("button", { name: "Chats" });
    const drawer = async () => {
      fireEvent.click(menu);
      return screen.findByRole("navigation", { name: "Chats and places" });
    };
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Trip to Lisbon" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-trip"));
    const opened = conversation.mock.calls.length;

    // The chat already open: the drawer closes, and the chat is not loaded again.
    fireEvent.click(await within(await drawer()).findByRole("button", { name: "Trip to Lisbon" }));
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();

    const rail = await drawer();
    fireEvent.change(within(rail).getByRole("searchbox", { name: "Search chats" }), {
      target: { value: "ferry" },
    });
    const found = await within(rail).findByRole("list", { name: "Chats found" });
    fireEvent.click(within(found).getByRole("button", { name: /Trip to Lisbon/ }));
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();
    expect(conversation.mock.calls.length).toBe(opened);
    // And no Back step to the chat it already shows: Back leaves it.
    const back = screen.queryByRole("button", { name: "Back to the previous chat" });
    if (back) {
      fireEvent.click(back);
      await waitFor(() => expect(conversation.mock.calls.length).toBe(opened + 1));
      expect(conversation.mock.calls.at(-1)?.[0]).not.toBe("c-trip");
    }
  });

  it("makes the narrow drawer modal for the keyboard: focus in, page inert, Esc back to ☰", async () => {
    wide(false);
    // As in a browser: nothing inside an inert part of the page can take the focus.
    const focus = HTMLElement.prototype.focus;
    const inertFocus = vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(function (
      this: HTMLElement,
    ) {
      if (!this.closest("[inert]")) focus.call(this);
    });
    onTestFinished(() => inertFocus.mockRestore());
    render(<App client={client({ conversations: vi.fn(async () => chats) })} />);
    const menu = await screen.findByRole("button", { name: "Chats" });
    const stage = document.querySelector(".stage") as HTMLElement;
    expect(stage.hasAttribute("inert")).toBe(false);
    menu.focus();
    fireEvent.click(menu);
    const drawer = await screen.findByRole("navigation", { name: "Chats and places" });
    const close = within(drawer).getByRole("button", { name: "Close chats" });
    await waitFor(() => expect(document.activeElement).toBe(close));
    expect(stage.hasAttribute("inert")).toBe(true); // Tab cannot reach the covered page
    // Esc in the search box clears its words first, and leaves the drawer open.
    const box = within(drawer).getByRole("searchbox", { name: "Search chats" });
    fireEvent.change(box, { target: { value: "lisbon" } });
    fireEvent.keyDown(box, { key: "Escape" });
    expect((box as HTMLInputElement).value).toBe("");
    expect(screen.getByRole("navigation", { name: "Chats and places" })).toBeTruthy();
    // Then Esc closes it and the focus goes back to ☰.
    fireEvent.keyDown(box, { key: "Escape" });
    expect(screen.queryByRole("navigation", { name: "Chats and places" })).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(menu));
    expect(stage.hasAttribute("inert")).toBe(false);
  });

  it("Esc in a chat's menu, rename or delete question ends that, not the drawer, from any of its buttons", async () => {
    wide(false);
    render(<App client={client({ conversations: vi.fn(async () => chats) })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Chats" }));
    const drawer = await screen.findByRole("navigation", { name: "Chats and places" });
    const more = await within(drawer).findByRole("button", { name: "More for Trip to Lisbon" });
    const open = () => screen.queryByRole("navigation", { name: "Chats and places" });

    fireEvent.click(more);
    fireEvent.keyDown(within(drawer).getByRole("menuitem", { name: "Rename" }), { key: "Escape" });
    expect(within(drawer).queryByRole("menu")).toBeNull();
    expect(open()).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(more));

    fireEvent.click(more);
    fireEvent.click(within(drawer).getByRole("menuitem", { name: "Rename" }));
    fireEvent.keyDown(within(drawer).getByRole("button", { name: "Save" }), { key: "Escape" });
    expect(within(drawer).queryByRole("textbox", { name: "New name for this chat" })).toBeNull();
    expect(open()).toBeTruthy();
    const again = within(drawer).getByRole("button", { name: "More for Trip to Lisbon" });
    await waitFor(() => expect(document.activeElement).toBe(again));

    fireEvent.click(again);
    fireEvent.click(within(drawer).getByRole("menuitem", { name: "Delete" }));
    const confirm = within(drawer).getByRole("group", { name: "Delete Trip to Lisbon?" });
    fireEvent.keyDown(within(confirm).getByRole("button", { name: "Delete" }), { key: "Escape" });
    expect(within(drawer).queryByRole("group", { name: "Delete Trip to Lisbon?" })).toBeNull();
    expect(open()).toBeTruthy();

    // With nothing open in the row, Esc closes the drawer as before.
    fireEvent.keyDown(within(drawer).getByRole("button", { name: "More for Trip to Lisbon" }), {
      key: "Escape",
    });
    expect(open()).toBeNull();
  });

  it("groups chats by day and month in the user's own calendar", () => {
    const now = new Date(2026, 11, 14, 9, 0); // local time: 09:00 on Dec 14
    const chat = (id: string, when: Date) => ({
      id,
      title: id,
      brain: null,
      created_at: when.toISOString(),
      last_active: when.toISOString(),
      messages: 2,
    });
    const groups = groupChats(
      [
        chat("this morning", new Date(2026, 11, 14, 0, 5)),
        chat("last night", new Date(2026, 11, 13, 23, 50)),
        chat("monday", new Date(2026, 11, 8, 12, 0)),
        chat("two weeks", new Date(2026, 10, 30, 12, 0)),
        chat("october", new Date(2026, 9, 2, 12, 0)),
        chat("october too", new Date(2026, 9, 1, 12, 0)),
        chat("last year", new Date(2025, 11, 20, 12, 0)),
      ],
      now,
    );
    expect(groups.map((g) => [g.label, g.chats.map((c) => c.id)])).toEqual([
      ["Today", ["this morning"]],
      ["Yesterday", ["last night"]],
      ["Previous 7 days", ["monday"]],
      ["Previous 30 days", ["two weeks"]],
      ["October", ["october", "october too"]],
      ["December 2025", ["last year"]],
    ]);
  });

  it("shows more chats on request, so the whole history is reachable", async () => {
    wide(true);
    const many = Array.from({ length: CHATS_PAGE }, (_, i) => ({
      id: `c${i}`,
      title: `Chat ${i}`,
      brain: null,
      created_at: at(i),
      last_active: at(i),
      messages: 2,
    }));
    const conversations = vi.fn(async (limit?: number) =>
      limit === CHATS_PAGE
        ? many
        : [
            ...many,
            {
              id: "c-old",
              title: "Old chat",
              brain: null,
              created_at: at(9000),
              last_active: at(9000),
              messages: 2,
            },
          ],
    );
    render(<App client={client({ conversations })} />);
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    await within(rail).findByRole("button", { name: "Chat 0" });
    expect(within(rail).queryByRole("button", { name: "Old chat" })).toBeNull();
    fireEvent.click(within(rail).getByRole("button", { name: "Show more chats" }));
    expect(await within(rail).findByRole("button", { name: "Old chat" })).toBeTruthy();
    expect(conversations).toHaveBeenLastCalledWith(CHATS_PAGE * 2);
    // Fewer than asked for: that is all of them.
    expect(within(rail).queryByRole("button", { name: "Show more chats" })).toBeNull();
  });

  it("stops asking for more at what the gateway lists, and says search finds older chats", async () => {
    wide(true);
    const row = (i: number) => ({
      id: `c${i}`,
      title: `Chat ${i}`,
      brain: null,
      created_at: at(i),
      last_active: at(i),
      messages: 2,
    });
    // A long history: every call gets as many chats as it asked for.
    const conversations = vi.fn(async (limit?: number) =>
      Array.from({ length: limit ?? CHATS_PAGE }, (_, i) => row(i)),
    );
    render(<App client={client({ conversations })} />);
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    await within(rail).findByRole("button", { name: "Chat 0" });
    expect(within(rail).queryByText("Older chats: search finds them.")).toBeNull();
    for (let n = CHATS_PAGE; n < CHATS_MOST; n += CHATS_PAGE) {
      fireEvent.click(within(rail).getByRole("button", { name: "Show more chats" }));
      await within(rail).findByRole("button", { name: `Chat ${n}` });
    }
    expect(within(rail).queryByRole("button", { name: "Show more chats" })).toBeNull();
    expect(within(rail).getByText("Older chats: search finds them.")).toBeTruthy();
    expect(Math.max(...conversations.mock.calls.map(([limit]) => limit ?? 0))).toBe(CHATS_MOST);
  }, 20_000);

  it("says a search failed instead of saying nothing matches, and takes no more than the gateway does", async () => {
    wide(true);
    const searchConversations = vi.fn(async (_q: string) => {
      throw new GatewayError("/conversations/search failed: HTTP 503", 503);
    });
    render(
      <App client={client({ conversations: vi.fn(async () => chats), searchConversations })} />,
    );
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    const box = within(rail).getByRole("searchbox", { name: "Search chats" });
    expect((box as HTMLInputElement).maxLength).toBe(SEARCH_MOST);
    fireEvent.change(box, { target: { value: "ferry" } });
    expect((await within(rail).findByRole("alert")).textContent).toBe(
      "Search didn't work. Try again.",
    );
    expect(within(rail).queryByText(/No chat matches/)).toBeNull();
  });

  it("lists a temporary chat once it is kept", async () => {
    wide(true);
    let kept = false;
    const temp = {
      id: "t1",
      title: "Gift ideas",
      brain: null,
      created_at: at(1),
      last_active: at(1),
      messages: 2,
    };
    const conversations = vi.fn(async () => (kept ? [temp, ...chats] : chats));
    const createConversation = vi.fn(async () => ({
      id: "t1",
      kind: "main" as const,
      title: null,
      brain: null,
      temporary: true,
    }));
    const keepConversation = vi.fn(async (_id: string) => {
      kept = true;
    });
    render(<App client={client({ conversations, createConversation, keepConversation })} />);
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    await within(rail).findByRole("button", { name: "Trip to Lisbon" });
    fireEvent.click(await place("Temporary chat"));
    fireEvent.click(await screen.findByRole("button", { name: "Keep this chat" }));
    await waitFor(() => expect(keepConversation).toHaveBeenCalledWith("t1"));
    expect(await within(rail).findByRole("button", { name: "Gift ideas" })).toBeTruthy();
  });

  it("renames a chat, makes it the main chat, and deletes it from the rail", async () => {
    wide(true);
    let titled = "Trip to Lisbon";
    let listed = [...chats];
    const conversations = vi.fn(async () =>
      listed.map((c) => (c.id === "c-trip" ? { ...c, title: titled } : c)),
    );
    const renameConversation = vi.fn(async (_id: string, title: string) => {
      titled = title;
    });
    const pinConversation = vi.fn(async () => {});
    const deleteConversation = vi.fn(async (id: string) => {
      listed = listed.filter((c) => c.id !== id);
    });
    render(
      <App
        client={client({
          conversations,
          renameConversation,
          pinConversation,
          deleteConversation,
        })}
      />,
    );
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    const more = async () =>
      fireEvent.click(
        await within(rail).findByRole("button", { name: /^More for Trip|^More for Porto/ }),
      );

    await more();
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Rename" }));
    const box = within(rail).getByRole("textbox", { name: "New name for this chat" });
    expect((box as HTMLInputElement).value).toBe("Trip to Lisbon");
    fireEvent.change(box, { target: { value: "  Porto weekend " } });
    fireEvent.click(within(rail).getByRole("button", { name: "Save" }));
    expect(await within(rail).findByRole("button", { name: "Porto weekend" })).toBeTruthy();
    expect(renameConversation).toHaveBeenCalledWith("c-trip", "Porto weekend");

    await more();
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Make main chat" }));
    await waitFor(() => expect(pinConversation).toHaveBeenCalledWith("c-trip"));

    await more();
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Delete" }));
    // Nothing is deleted until the user confirms.
    expect(deleteConversation).not.toHaveBeenCalled();
    const confirm = within(rail).getByRole("group", { name: "Delete Porto weekend?" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(within(rail).queryByRole("button", { name: "Porto weekend" })).toBeNull(),
    );
    expect(deleteConversation).toHaveBeenCalledWith("c-trip");
  });

  it("starts a new chat when the open one is deleted, and keeps it when Cancel is picked", async () => {
    wide(true);
    const conversation = vi.fn(async (id: string) => ({
      id,
      kind: "main" as const,
      title: "Trip to Lisbon",
      brain: null,
    }));
    const createConversation = vi.fn(async () => ({
      id: "c-fresh",
      kind: "main" as const,
      title: null,
      brain: null,
    }));
    const deleteConversation = vi.fn(async () => {});
    render(
      <App
        client={client({
          conversations: vi.fn(async () => chats),
          conversation,
          deleteConversation,
          createConversation,
        })}
      />,
    );
    const rail = await screen.findByRole("navigation", { name: "Chats and places" });
    fireEvent.click(await within(rail).findByRole("button", { name: "Trip to Lisbon" }));
    await waitFor(() => expect(conversation).toHaveBeenCalledWith("c-trip"));
    const menu = () => within(rail).getByRole("button", { name: "More for Trip to Lisbon" });
    fireEvent.click(menu());
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(rail).getByRole("button", { name: "Cancel" }));
    expect(deleteConversation).not.toHaveBeenCalled();
    fireEvent.click(menu());
    fireEvent.click(within(rail).getByRole("menuitem", { name: "Delete" }));
    const before = createConversation.mock.calls.length;
    fireEvent.click(
      within(within(rail).getByRole("group", { name: "Delete Trip to Lisbon?" })).getByRole(
        "button",
        { name: "Delete" },
      ),
    );
    await waitFor(() => expect(deleteConversation).toHaveBeenCalledWith("c-trip"));
    await waitFor(() => expect(createConversation.mock.calls.length).toBeGreaterThan(before));
  });

  it("offers Fork and Export only once the chat has something in it", async () => {
    wide(true);
    render(<App client={client()} />);
    expect(await screen.findByLabelText("Message")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Fork this chat" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Export this chat" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("button", { name: "Fork this chat" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Export this chat" })).toBeTruthy();
  });

  it("names chats short enough for the rail", () => {
    const now = Date.parse("2026-12-07T12:00:00Z");
    const ago = (m: number) => new Date(now - m * 60_000).toISOString();
    expect([0, 40, 120, 600, 60 * 30, 60 * 24 * 30].map((m) => since(ago(m), now))).toEqual([
      "now",
      "40m",
      "2h",
      "10h",
      "1d",
      "4w",
    ]);
    const chat = chats[1] as (typeof chats)[number];
    expect(chatName(chat, false)).toBe("Trip to Lisbon");
    expect(chatName({ ...chat, title: null, pinned: true }, false)).toBe("Main chat");
    expect(chatName(chat, true)).toBe("Temporary chat");
    expect(chatName(undefined, false)).toBe("New chat");
    expect(chatName(undefined, false, "Plan Saturday\nwith Maya")).toBe("Plan Saturday");
  });
});

describe("Running now (R2-06)", () => {
  const helper = {
    id: 3,
    title: "Compare 5 laptops",
    status: "working",
    created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
    waiting: null,
  } as Helper;
  const run = {
    id: 7,
    title: "Compare kettles",
    status: "running",
    created_at: new Date(Date.now() - 2 * 60_000).toISOString(),
    steps: 3,
    steps_done: 1,
  } as WorkflowRun;
  const reminder = {
    id: 4,
    kind: "reminder",
    text: "Call mom",
    next: "Mon 21 Dec 09:00",
  } as Scheduled;
  const busy = () =>
    client({
      helpers: vi.fn(async () => [helper, { ...helper, id: 2, status: "done" as const }]),
      workflowRuns: vi.fn(async () => [run, { ...run, id: 6, status: "done" as const }]),
      scheduled: vi.fn(async () => [reminder]),
    });

  it("lists helpers, workflow runs and scheduled items, each with Stop or Cancel", async () => {
    render(<RunningNow client={busy()} />);
    expect(await screen.findByText("Compare 5 laptops")).toBeTruthy();
    expect(screen.getByText("helper · for 5 minutes")).toBeTruthy();
    expect(screen.getByText("Compare kettles")).toBeTruthy();
    expect(screen.getByText("workflow · 1 of 3 steps done · for 2 minutes")).toBeTruthy();
    expect(screen.getByText("Call mom")).toBeTruthy();
    expect(screen.getByText("reminder · due Mon 21 Dec 09:00")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop Compare 5 laptops" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop Compare kettles" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel Call mom" })).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(3); // the finished ones are left out
  });

  it("says when nothing is running", async () => {
    render(<RunningNow client={client()} />);
    expect(await screen.findByText("Nothing is running.")).toBeTruthy();
  });

  it("Stop calls stopHelper or stopWorkflowRun, then reads the lists again", async () => {
    const stopHelper = vi.fn(async (id: number) => ({
      stopped: true,
      helper: { ...helper, id, status: "stopped" as const },
    }));
    const stopWorkflowRun = vi.fn(async (id: number) => ({
      stopped: true,
      run: { ...run, id, status: "stopped" as const },
    }));
    const c = { ...busy(), stopHelper, stopWorkflowRun };
    render(<RunningNow client={c} />);
    fireEvent.click(await screen.findByRole("button", { name: "Stop Compare 5 laptops" }));
    await waitFor(() => expect(stopHelper).toHaveBeenCalledWith(3));
    fireEvent.click(await screen.findByRole("button", { name: "Stop Compare kettles" }));
    await waitFor(() => expect(stopWorkflowRun).toHaveBeenCalledWith(7));
    expect(stopHelper).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(c.helpers).toHaveBeenCalledTimes(3));
  });

  it("asks before cancelling a scheduled item; keeping it cancels nothing", async () => {
    const c = busy();
    render(<RunningNow client={c} />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel Call mom" }));
    expect(c.cancelScheduled).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "No, keep it" }));
    expect(screen.queryByRole("button", { name: "No, keep it" })).toBeNull();
    expect(c.cancelScheduled).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel Call mom" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel “Call mom”" }));
    await waitFor(() => expect(c.cancelScheduled).toHaveBeenCalledWith(4));
  });

  it("says when Stop did not work", async () => {
    const c = { ...busy(), stopHelper: vi.fn(async () => Promise.reject(new Error("HTTP 500"))) };
    render(<RunningNow client={c} />);
    fireEvent.click(await screen.findByRole("button", { name: "Stop Compare 5 laptops" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't stop it");
  });

  it("opens from Running now in the places, on narrow windows too", async () => {
    render(<App client={busy()} />);
    fireEvent.click(await place("Running now"));
    expect(await screen.findByRole("dialog", { name: "Running now" })).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Stop Compare kettles" })).toBeTruthy();
  });
});
