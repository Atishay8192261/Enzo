import type {
  AccountsClient,
  ChatClient,
  FilesClient,
  GoalsClient,
  ImagesClient,
  LibraryClient,
  TelegramClient,
} from "@enzo/chat";
import { NO_USAGE } from "@enzo/chat";
import type { AgentEvent, Card, Goal, LibraryItem } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App.tsx";
import { Cards } from "./Cards.tsx";
import { Goals } from "./Goals.tsx";
import { Library, parseCsv } from "./Library.tsx";
import { Markdown } from "./Markdown.tsx";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

type Client = ChatClient &
  AccountsClient &
  ImagesClient &
  FilesClient &
  LibraryClient &
  GoalsClient &
  TelegramClient;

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

const TELEGRAM = {
  connected: false,
  state: "off" as const,
  bot: null,
  paired: false,
  owner: null,
  deliver: true,
  waiting: [],
  last_contact: null,
  problem: null,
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
    health: async () => ({ status: "ok", version: "1", env: "test" }),
    brains: async () => [],
    createConversation: async () => conversation,
    conversation: async () => conversation,
    messages: async () => [],
    chooseBrain: vi.fn(async () => {}),
    send: () => events(),
    resume: () => events(),
    decide: vi.fn(async () => {}),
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
    telegram: vi.fn(async () => TELEGRAM),
    pairTelegram: vi.fn(none),
    unpairTelegram: vi.fn(none),
    telegramDeliver: vi.fn(none),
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
    fireEvent.click(await screen.findByRole("button", { name: "Goals" }));
    expect(await screen.findByRole("dialog", { name: "Goals" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close goals" }));
    fireEvent.click(screen.getByRole("button", { name: "Library" }));
    expect(await screen.findByRole("dialog", { name: "Library" })).toBeTruthy();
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
