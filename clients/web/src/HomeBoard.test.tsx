import type {
  Automation,
  Home,
  HomeDeadline,
  HomeHappened,
  HomeNeed,
  HomeSetup,
  HomeSuggestion,
  Panel,
  PanelBlock,
} from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DONE_MS,
  HomeBoard,
  type HomeBoardClient,
  localUnit,
  START_WAIT_MS,
  useCardStates,
} from "./HomeBoard.tsx";
import { PanelPreview, type PreviewClient, readPreview, refreshWords } from "./PanelPreview.tsx";
import { homeOf, panelOf, suggestionOf } from "./places.testing.ts";
import { fakeTab, signInFake } from "./signIn.testing.ts";

afterEach(cleanup);

const happened = (key: string, some: Partial<HomeHappened> = {}): HomeHappened => ({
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
  key,
  running: false,
  ...some,
});

const user = (key: string, title: string, some: Partial<Panel> = {}): Panel =>
  panelOf(key, title, {
    builtin: false,
    icon: "chart",
    chat_id: `chat-${key}`,
    refreshed_at: "2026-12-17T09:40:00",
    every: "daily",
    ...some,
  });

function fake(home: Home, more: Partial<HomeBoardClient> = {}): HomeBoardClient {
  return {
    home: vi.fn(async () => home),
    dismissHappened: vi.fn(async () => {}),
    dismissConnect: vi.fn(async () => {}),
    cancelWatch: vi.fn(async () => {}),
    hidePanel: vi.fn(async () => {}),
    shareLocation: vi.fn(async () => {}),
    forgetLocation: vi.fn(async () => {}),
    showPanel: vi.fn(async () => {}),
    refreshPanel: vi.fn(async () => ({}) as Panel),
    movePanel: vi.fn(async () => ({}) as Panel),
    saveHomeLayout: vi.fn(async () => {}),
    deletePanel: vi.fn(async () => {}),
    keepInLibrary: vi.fn(),
    feed: vi.fn(async () => ({ items: [], unread: 0, seen_at: null })),
    feedSeen: vi.fn(async () => ({ items: [], unread: 0, seen_at: null })),
    ideas: vi.fn(async () => []),
    addIdea: vi.fn(),
    closeIdea: vi.fn(),
    goals: vi.fn(async () => ({ goals: [], file: null })),
    file: vi.fn(),
    library: vi.fn(async () => ({ items: [], folder: "~/Enzo", by_meaning: true })),
    libraryText: vi.fn(),
    removeFromLibrary: vi.fn(),
    helpers: vi.fn(async () => []),
    workflowRuns: vi.fn(async () => []),
    scheduled: vi.fn(async () => []),
    stopHelper: vi.fn(),
    stopWorkflowRun: vi.fn(),
    cancelScheduled: vi.fn(),
    sessionApprovals: vi.fn(async () => []),
    revokeSessionApproval: vi.fn(),
    ...signInFake(),
    ...more,
  } as unknown as HomeBoardClient;
}

function board(client: HomeBoardClient, props: Partial<Parameters<typeof HomeBoard>[0]> = {}) {
  return render(board.element(client, props));
}
board.element = (client: HomeBoardClient, props: Partial<Parameters<typeof HomeBoard>[0]> = {}) => (
  <HomeBoard
    client={client}
    chat={null}
    version={[]}
    refresh={0}
    unread={0}
    seenAfter={0}
    onSeen={() => {}}
    onOpenChat={() => {}}
    onOpenNeed={() => {}}
    onOpenAccounts={() => {}}
    onGoogleSetup={() => {}}
    onWrite={() => {}}
    onStartIdea={async () => true}
    onIdeasChange={() => {}}
    onMakePanel={() => {}}
    busy={false}
    onSend={() => {}}
    onMenu={() => {}}
    {...props}
  />
);

/** Home with its card states kept outside it, as the app keeps them. */
function Kept({
  client,
  onSend,
  open,
  busy,
}: {
  client: HomeBoardClient;
  onSend: (text: string) => void;
  open: boolean;
  busy: boolean;
}) {
  const cards = useCardStates(busy, onSend, () => {});
  return open ? board.element(client, { onSend, busy, cards }) : null;
}

const need = (
  kind: HomeNeed["kind"],
  text: string,
  opens: Partial<HomeNeed["opens"]>,
): HomeNeed => ({
  kind,
  text,
  at: null,
  opens: {
    kind: "chat",
    conversation_id: null,
    approval_id: null,
    watch_id: null,
    url: null,
    ...opens,
  },
});

describe("Home's bands (ADR 0101)", () => {
  it("draws the bands in order and leaves out each one that is empty", async () => {
    const full = homeOf({
      setup: { step: "model", text: "Connect a model account.", connect: [] },
      needs_you: [
        need("approval", "Send the email?", { conversation_id: "c1", approval_id: "a1" }),
      ],
      today: {
        headline: "Thu 17 Dec: 2 events.",
        text: "Thu 17 Dec: 2 events.\n\n- 10:00 Standup",
      },
      happened: [happened("a")],
      suggestions: [
        suggestionOf({
          id: 5,
          text: "Plan the trip",
          why: "You asked 3 times.",
          source: "enzo",
          status: "open",
          created_at: "2026-12-01T00:00:00Z",
          closed_at: null,
          conversation_id: null,
        }),
      ],
      panels: [panelOf("goals", "Goals")],
    });
    board(fake(full));
    await screen.findByRole("region", { name: "Set up" });
    const names = screen.getAllByRole("region", {
      name: /^(Set up|Needs you|Today|Happened|Suggestions|Panels|New panel)$/,
    });
    expect(names.map((r) => r.getAttribute("aria-label"))).toEqual([
      "Set up",
      "Needs you",
      "Today",
      "Happened",
      "Suggestions",
      "Panels",
      "New panel",
    ]);
    cleanup();
    board(fake(homeOf({ setup: { step: "google", text: "Connect Google.", connect: [] } })));
    await screen.findByRole("region", { name: "Set up" });
    for (const gone of ["Needs you", "Today", "Happened", "Suggestions"])
      expect(screen.queryByRole("region", { name: gone })).toBeNull();
    expect(screen.getByRole("region", { name: "New panel" })).toBeTruthy();
  });

  it("signs in to Google from the setup card, and says so when the card is gone (ADR 0130)", async () => {
    const { tab, open } = fakeTab();
    const signIn = signInFake();
    let step: HomeSetup | null = { step: "google", text: "Connect Google.", connect: [] };
    const onAccounts = vi.fn();
    board(fake(homeOf(), { ...signIn, home: vi.fn(async () => homeOf({ setup: step })) }), {
      onAccounts,
    });
    fireEvent.click(await screen.findByRole("button", { name: "Connect Google" }));
    await screen.findByText(/Finish signing in with Google in the new tab/);
    expect(open).toHaveBeenCalledTimes(1);
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/google/1");
    step = null;
    signIn.finish();
    await waitFor(
      () => expect(screen.queryByRole("region", { name: "Enzo can do more" })).toBeNull(),
      { timeout: 4000 },
    );
    expect(screen.getByText("Signed in to Google as ada@example.com.")).toBeTruthy();
    expect(onAccounts).toHaveBeenCalled();
  });

  it("leaves the next account to the chat's welcome when that shows beside it (ADR 0130)", async () => {
    const home = homeOf({ setup: { step: "model", text: "Connect a model.", connect: [] } });
    board(fake(home), { askedInChat: true });
    await screen.findByRole("region", { name: "New panel" });
    expect(screen.queryByRole("region", { name: "Enzo can do more" })).toBeNull();
  });

  it("offers ChatGPT in one press where no model is connected, and the other accounts beside it", async () => {
    const { tab } = fakeTab();
    const onOpenAccounts = vi.fn();
    board(fake(homeOf({ setup: { step: "model", text: "Connect a model.", connect: [] } })), {
      onOpenAccounts,
    });
    fireEvent.click(await screen.findByRole("button", { name: "Continue with ChatGPT" }));
    await screen.findByText("Finish signing in with ChatGPT in the new tab.");
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/chatgpt/1");
    expect(onOpenAccounts).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Use another account or an API key" }));
    expect(onOpenAccounts).toHaveBeenCalledTimes(1);
  });

  it("Needs you: keycap cards open the chat at the approval, and a web address in a new tab", async () => {
    const onOpenNeed = vi.fn();
    board(
      fake(
        homeOf({
          needs_you: [
            need("approval", "Send the email?", { conversation_id: "c1", approval_id: "a1" }),
            need("drafts", "2 reply drafts Enzo wrote", {
              kind: "url",
              url: "https://mail.google.com/mail/#drafts",
            }),
          ],
        }),
      ),
      { onOpenNeed },
    );
    fireEvent.click(await screen.findByRole("button", { name: "Review Send the email?" }));
    expect(onOpenNeed).toHaveBeenCalledWith(expect.objectContaining({ approval_id: "a1" }));
    const link = screen.getByRole("link", { name: "Review 2 reply drafts Enzo wrote" });
    expect(link.getAttribute("href")).toBe("https://mail.google.com/mail/#drafts");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("never links a web address that is not http or https", async () => {
    board(
      fake(
        homeOf({
          needs_you: [need("drafts", "Drafts", { kind: "url", url: "javascript:alert(1)" })],
        }),
      ),
    );
    await screen.findByText("Drafts");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("Happened: running work first with the shimmer, finished work with a check, × dismisses", async () => {
    const client = fake(
      homeOf({
        happened: [
          happened("running:helper:c9", {
            kind: "helper",
            text: "Helper #3 “Compare kettles” is working.",
            running: true,
            conversation_id: "c9",
          }),
          happened("reminder:1"),
        ],
      }),
    );
    const onOpenChat = vi.fn();
    board(client, { onOpenChat });
    const band = await screen.findByRole("region", { name: "Happened" });
    expect(within(band).getByRole("status").className).toContain("shimmer");
    expect(within(band).queryByRole("button", { name: /^Dismiss: Helper/ })).toBeNull();
    expect(band.querySelectorAll(".check")).toHaveLength(1);
    fireEvent.click(within(band).getByText("Reminder: Water the plants"));
    expect(onOpenChat).toHaveBeenCalledWith("c-home");
    fireEvent.click(
      within(band).getByRole("button", { name: "Dismiss: Reminder: Water the plants" }),
    );
    await waitFor(() => expect(client.dismissHappened).toHaveBeenCalledWith("reminder:1"));
    await waitFor(() => expect(screen.queryByText("Reminder: Water the plants")).toBeNull());
  });

  it("keeps what it showed when the gateway lists it no more, and brings back a card whose dismissal failed", async () => {
    const reminder = happened("reminder:1", { new: true });
    let listed = [reminder];
    const client = fake(homeOf(), {
      home: vi.fn(async () => homeOf({ happened: listed })),
      dismissHappened: vi.fn(async () => {
        throw new Error("HTTP 500: no");
      }),
    });
    const { rerender } = board(client);
    await screen.findByText("Reminder: Water the plants");
    await waitFor(() => expect(client.feedSeen).toHaveBeenCalledWith(reminder.at));
    listed = []; // marked seen: the gateway stops listing it
    rerender(
      <HomeBoard
        client={client}
        chat={null}
        version={[]}
        refresh={1}
        unread={0}
        seenAfter={0}
        onSeen={() => {}}
        onOpenChat={() => {}}
        onOpenNeed={() => {}}
        onOpenAccounts={() => {}}
        onGoogleSetup={() => {}}
        onWrite={() => {}}
        onStartIdea={async () => true}
        onIdeasChange={() => {}}
        onMakePanel={() => {}}
        busy={false}
        onSend={() => {}}
        onMenu={() => {}}
      />,
    );
    await waitFor(() => expect(client.home).toHaveBeenCalledTimes(2), { timeout: 3000 });
    expect(screen.getByText("Reminder: Water the plants")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss: Reminder: Water the plants" }));
    expect((await screen.findByText(/Couldn't dismiss it: no/)).getAttribute("role")).toBe("alert");
    expect(screen.getByText("Reminder: Water the plants")).toBeTruthy();
  });

  it("reads Home at most once a second, however much it hears", async () => {
    const client = fake(homeOf());
    const { rerender } = board(client);
    await waitFor(() => expect(client.home).toHaveBeenCalledTimes(1));
    for (let n = 1; n <= 5; n++)
      rerender(
        <HomeBoard
          client={client}
          chat={null}
          version={[]}
          refresh={n}
          unread={0}
          seenAfter={0}
          onSeen={() => {}}
          onOpenChat={() => {}}
          onOpenNeed={() => {}}
          onOpenAccounts={() => {}}
          onGoogleSetup={() => {}}
          onWrite={() => {}}
          onStartIdea={async () => true}
          onIdeasChange={() => {}}
          onMakePanel={() => {}}
          busy={false}
          onSend={() => {}}
          onMenu={() => {}}
        />,
      );
    await waitFor(() => expect(client.home).toHaveBeenCalledTimes(2), { timeout: 3000 });
    await new Promise((r) => setTimeout(r, 300));
    expect(client.home).toHaveBeenCalledTimes(2);
  });

  it("Suggestions: Try starts it, Dismiss closes it", async () => {
    const idea = {
      id: 5,
      text: "Plan the trip",
      why: "You asked 3 times.",
      source: "enzo" as const,
      status: "open" as const,
      created_at: "2026-12-01T00:00:00Z",
      closed_at: null,
      conversation_id: null,
    };
    const closeIdea = vi.fn(async () => idea);
    const onStartIdea = vi.fn(async () => true);
    board(fake(homeOf({ suggestions: [suggestionOf(idea)] }), { closeIdea }), { onStartIdea });
    const card = await screen.findByRole("region", { name: "Plan the trip" });
    expect(card.textContent).toContain("You asked 3 times.");
    fireEvent.click(within(card).getByRole("button", { name: "Try: Plan the trip" }));
    await waitFor(() => expect(closeIdea).toHaveBeenCalledWith(5, "started"));
    expect(onStartIdea).toHaveBeenCalledWith("Plan the trip");
    fireEvent.click(within(card).getByRole("button", { name: "Dismiss: Plan the trip" }));
    await waitFor(() => expect(closeIdea).toHaveBeenCalledWith(5, "dismissed"));
  });
});

const pattern = (some: Partial<HomeSuggestion> = {}): HomeSuggestion =>
  suggestionOf(
    {
      id: 8,
      text: "Make a playbook for “the weekly sales numbers”",
      why: null,
      source: "enzo",
      status: "open",
      created_at: "2026-12-01T00:00:00Z",
      closed_at: null,
      conversation_id: null,
    },
    {
      kind: "pattern",
      ask: "the weekly sales numbers",
      routine: { weekday: "Monday", time: null },
      parts: [
        { text: "You ask for ", strong: false },
        { text: "the weekly sales numbers", strong: true },
        { text: " on ", strong: false },
        { text: "Mondays", strong: true },
      ],
      schedule_text: "Every Monday at 09:00: the weekly sales numbers",
      ...some,
    },
  );

const deadline = (some: Partial<HomeDeadline> = {}): HomeNeed => {
  const d: HomeDeadline = {
    key: "deadline:t1",
    kind: "bill",
    sender: "Power Co",
    subject: "Your invoice is due Jan 5",
    at: new Date().toISOString(),
    gmail_url: "https://mail.google.com/mail/u/0/#inbox/abc",
    ...some,
  };
  return {
    ...need("deadline", d.subject, { kind: "url", url: d.gmail_url }),
    kind: "deadline",
    deadline: d,
  };
};

describe("Home cards that come to you (ADR 0102)", () => {
  it("draws a pattern in two tones and sends its schedule words", async () => {
    const onSend = vi.fn();
    board(fake(homeOf({ suggestions: [pattern()] })), { onSend });
    const card = await screen.findByRole("region", { name: /weekly sales/ });
    expect(within(card).getByText("Mondays").tagName).toBe("B");
    expect(within(card).getByText("You ask for").tagName).toBe("SPAN");
    fireEvent.click(within(card).getByRole("button", { name: "Every Monday" }));
    expect(onSend).toHaveBeenCalledWith("Every Monday at 09:00: the weekly sales numbers");
    expect(within(card).getByRole("button", { name: "Playbook" })).toHaveProperty("disabled", true);
  });

  it("offers Playbook with the idea's own words, and only Playbook when there is no routine", async () => {
    const onSend = vi.fn();
    board(
      fake(
        homeOf({
          suggestions: [
            pattern(),
            pattern({ id: 9, ask: "x", routine: null, schedule_text: null, text: "Plain" }),
          ],
        }),
      ),
      { onSend },
    );
    const [card] = await screen.findAllByRole("region", { name: /playbook/ });
    fireEvent.click(within(card as HTMLElement).getByRole("button", { name: "Playbook" }));
    expect(onSend).toHaveBeenCalledWith("Make a playbook for “the weekly sales numbers”");
    const plain = await screen.findByRole("region", { name: "Plain" });
    expect(within(plain).queryByRole("button", { name: /^Try/ })).toBeNull();
    expect(within(plain).queryByRole("button", { name: /^Every/ })).toBeNull();
    fireEvent.click(within(plain).getByRole("button", { name: "Playbook" }));
    expect(onSend).toHaveBeenLastCalledWith("Plain");
  });

  it("signs in from a connection card, and × dismisses it at once", async () => {
    const client = fake(
      homeOf({
        setup: {
          step: null,
          text: null,
          connect: [
            {
              service: "google",
              label: "Google",
              reason: "read your calendar",
              text: "Connect Google so Enzo can read your calendar.",
              settings_section: "connections",
            },
            {
              service: "model",
              label: "a model",
              reason: "answer",
              text: "Connect a model so Enzo can answer.",
              settings_section: "accounts",
            },
          ],
        },
      }),
    );
    const { tab } = fakeTab();
    const onOpenAccounts = vi.fn();
    board(client, { onOpenAccounts });
    const card = await screen.findByRole("region", { name: "Connect Google" });
    expect(screen.queryByRole("region", { name: "Enzo can do more" })).toBeNull();
    fireEvent.click(within(card).getByRole("button", { name: "Connect" }));
    await within(card).findByText(/Finish signing in with Google in the new tab/);
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/google/1");
    expect(onOpenAccounts).not.toHaveBeenCalled();
    fireEvent.click(
      within(screen.getByRole("region", { name: "Connect a model" })).getByRole("button", {
        name: "Connect",
      }),
    );
    expect(onOpenAccounts).toHaveBeenCalledTimes(1);
    fireEvent.click(within(card).getByRole("button", { name: /^Dismiss/ }));
    expect(screen.queryByRole("region", { name: "Connect Google" })).toBeNull();
    await waitFor(() => expect(client.dismissConnect).toHaveBeenCalledWith("google"));
  });

  it("links a deadline card to Gmail only, as plain text", async () => {
    const client = fake(
      homeOf({
        needs_you: [
          deadline(),
          deadline({
            key: "deadline:t2",
            kind: "invite",
            subject: "<b>Win</b> a prize",
            gmail_url: "https://evil.example/mail.google.com/",
          }),
        ],
      }),
    );
    board(client);
    const bill = await screen.findByRole("region", { name: "Bill: Your invoice is due Jan 5" });
    const open = within(bill).getByRole("link", { name: "Open" });
    expect(open.getAttribute("href")).toBe("https://mail.google.com/mail/u/0/#inbox/abc");
    expect(open.getAttribute("rel")).toBe("noopener noreferrer");
    expect(open.getAttribute("target")).toBe("_blank");
    const bad = screen.getByRole("region", { name: "Invitation: <b>Win</b> a prize" });
    expect(within(bad).queryByRole("link")).toBeNull();
    expect(bad.querySelector("b")).toBeNull();
    fireEvent.click(within(bill).getByRole("button", { name: /^Dismiss/ }));
    await waitFor(() => expect(client.dismissHappened).toHaveBeenCalledWith("deadline:t1"));
  });

  it("sends Remind me, shows the shimmer while the turn runs, then Done, then goes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const onSend = vi.fn();
      const client = fake(homeOf({ needs_you: [deadline()] }));
      const props = { client, onSend };
      const { rerender } = board(client, props);
      const card = await screen.findByRole("region", { name: /^Bill/ });
      fireEvent.click(within(card).getByRole("button", { name: "Remind me" }));
      expect(onSend).toHaveBeenCalledWith(
        "Remind me about Your invoice is due Jan 5 from Power Co",
      );
      expect(card.querySelector(".shimmer")).toBeTruthy();
      expect(within(card).getByRole("button", { name: "Remind me" })).toHaveProperty(
        "disabled",
        true,
      );
      const again = (busy: boolean) =>
        rerender(
          <HomeBoard
            client={client}
            chat={null}
            version={[]}
            refresh={0}
            unread={0}
            seenAfter={0}
            onSeen={() => {}}
            onOpenChat={() => {}}
            onOpenNeed={() => {}}
            onOpenAccounts={() => {}}
            onGoogleSetup={() => {}}
            onWrite={() => {}}
            onStartIdea={async () => true}
            onIdeasChange={() => {}}
            onMakePanel={() => {}}
            busy={busy}
            onSend={onSend}
            onMenu={() => {}}
          />,
        );
      again(true);
      expect(card.querySelector(".shimmer")).toBeTruthy();
      again(false);
      expect(within(card).getByText("Done")).toBeTruthy();
      expect(card.querySelector(".shimmer")).toBeNull();
      await vi.advanceTimersByTimeAsync(DONE_MS + 10);
      expect(screen.queryByRole("region", { name: /^Bill/ })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps a card working, then Done, across Home closing while its turn runs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const onSend = vi.fn();
      const client = fake(homeOf({ needs_you: [deadline()] }));
      const { rerender } = render(<Kept client={client} onSend={onSend} open busy={false} />);
      const card = await screen.findByRole("region", { name: /^Bill/ });
      fireEvent.click(within(card).getByRole("button", { name: "Remind me" }));
      // Chat opens (Home goes), the turn runs and ends while Home is closed.
      rerender(<Kept client={client} onSend={onSend} open={false} busy={false} />);
      rerender(<Kept client={client} onSend={onSend} open={false} busy />);
      rerender(<Kept client={client} onSend={onSend} open={false} busy={false} />);
      rerender(<Kept client={client} onSend={onSend} open busy={false} />);
      const back = await screen.findByRole("region", { name: /^Bill/ });
      expect(within(back).getByText("Done")).toBeTruthy();
      await act(async () => void (await vi.advanceTimersByTimeAsync(DONE_MS + 10)));
      expect(screen.queryByRole("region", { name: /^Bill/ })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("puts a card back, with a note, when Chat never starts its turn", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const onSend = vi.fn();
      const client = fake(homeOf({ needs_you: [deadline()] }));
      board(client, { onSend });
      const card = await screen.findByRole("region", { name: /^Bill/ });
      fireEvent.click(within(card).getByRole("button", { name: "Remind me" }));
      expect(card.querySelector(".shimmer")).toBeTruthy();
      await act(async () => void (await vi.advanceTimersByTimeAsync(START_WAIT_MS + 10)));
      expect(card.querySelector(".shimmer")).toBeNull();
      expect(within(card).getByRole("button", { name: "Remind me" })).toHaveProperty(
        "disabled",
        false,
      );
      expect(screen.getByText("Couldn't start that in Chat: try again.")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("cancels an automation only after asking", async () => {
    const items: Automation[] = [
      { kind: "task", id: 1, text: "Every Friday 17:00 · file hours", next: "Fri 17:00" },
      { kind: "watch", id: 2, text: "Watch: the flight price", next: "in 3 h" },
      { kind: "panel", id: 3, text: "Panel: Weather", next: "daily" },
    ];
    const client = fake(homeOf({ panels: [panelOf("automations", "Automations", { items })] }));
    board(client);
    const card = await screen.findByRole("region", { name: "Automations" });
    expect(within(card).getAllByRole("listitem")).toHaveLength(3);
    expect(within(card).getByText("Fri 17:00")).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: /^Cancel: Watch/ }));
    expect(client.cancelWatch).not.toHaveBeenCalled();
    fireEvent.click(within(card).getByRole("button", { name: "No" }));
    expect(client.cancelWatch).not.toHaveBeenCalled();
    fireEvent.click(within(card).getByRole("button", { name: /^Cancel: Watch/ }));
    fireEvent.click(within(card).getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(client.cancelWatch).toHaveBeenCalledWith(2));
    expect(within(card).getAllByRole("listitem")).toHaveLength(2);
    fireEvent.click(within(card).getByRole("button", { name: /^Cancel: Every Friday/ }));
    fireEvent.click(within(card).getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(client.cancelScheduled).toHaveBeenCalledWith(1));
    fireEvent.click(within(card).getByRole("button", { name: /^Cancel: Panel/ }));
    fireEvent.click(within(card).getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(client.deletePanel).toHaveBeenCalledWith(3));
  });

  it("opens the Copy and Reply menu on a right-click with the card's words", async () => {
    const onMenu = vi.fn();
    board(fake(homeOf({ happened: [happened("a")] })), { onMenu });
    const target = (await screen.findByText("Reminder: Water the plants")).closest("section");
    fireEvent.contextMenu(target as HTMLElement);
    expect(onMenu).toHaveBeenCalledOnce();
    expect(onMenu.mock.calls[0]?.[0].text).toBe("Reminder: Water the plants");
  });
});

const ALL_BLOCKS: PanelBlock[] = [
  { type: "summary", text: "Two parcels: **Thursday** and a late one." },
  {
    type: "stat",
    value: "42",
    label: "Open orders",
    change: { direction: "up", text: "3 since Monday" },
  },
  { type: "stat", value: "7", label: "Late", change: { direction: "down", text: "2 fewer" } },
  {
    type: "list",
    rows: [
      { title: "Boots", detail: "Royal Mail", value: "Thu" },
      { title: "Lamp", detail: "", value: "Fri" },
    ],
  },
  {
    type: "table",
    columns: ["Item", "Due"],
    rows: [
      ["Rent", "1st"],
      ["Phone", "9th"],
    ],
  },
  { type: "bars", values: [1, 4, 2, 8], first_label: "Mon", last_label: "Thu" },
  { type: "progress", label: "Passport", value: 3, max: 5 },
  {
    type: "tiles",
    tiles: [
      { value: "12", label: "Unread" },
      { value: "3", label: "Today" },
    ],
  },
];

describe("Panels (ADR 0101 #4)", () => {
  it("draws a row's sparkline and change, and moves as bars from the middle", async () => {
    board(
      fake(
        homeOf({
          panels: [
            user("9", "Market", {
              blocks: [
                {
                  type: "list",
                  rows: [
                    {
                      title: "AAPL",
                      detail: "Apple",
                      value: "$332.67",
                      spark: [340, 338, 333, 332.67],
                      change: { direction: "down", text: "1.77%" },
                    },
                    { title: "Plain", detail: "", value: "1" },
                  ],
                },
                {
                  type: "moves",
                  label: "Today's move",
                  rows: [
                    { label: "AAPL", value: -1.77, text: "-1.77%" },
                    { label: "NVDA", value: 3.54, text: "+3.54%" },
                  ],
                },
              ],
            }),
          ],
        }),
      ),
    );
    const card = await screen.findByRole("region", { name: "Market" });
    const spark = within(card).getByRole("img", { name: "From 340 to 332.67" });
    expect(spark.querySelector("polyline")?.getAttribute("points")?.split(" ")).toHaveLength(4);
    expect(card.querySelectorAll(".spark")).toHaveLength(1); // the plain row has none
    expect(within(card).getByText("1.77%").closest(".change")?.textContent).toContain("↓");
    expect(within(card).getByText("Today's move")).toBeTruthy();
    const fills = [...card.querySelectorAll<HTMLElement>(".pb-moves .fill")];
    // NVDA is the largest: half the track, right of the middle; AAPL about a quarter, left of it.
    expect(fills.map((f) => [f.style.left, f.style.width])).toEqual([
      ["25%", "25%"],
      ["50%", "50%"],
    ]);
    expect(within(card).getByText("+3.54%").textContent).toContain("up");
  });

  it("draws each of the seven blocks as the design sizes it", async () => {
    board(fake(homeOf({ panels: [user("7", "Everything", { blocks: ALL_BLOCKS })] })));
    const card = await screen.findByRole("region", { name: "Everything" });
    // summary: two tones, the bold part set apart
    expect(card.querySelector(".pb-summary b")?.textContent).toBe("Thursday");
    // stat: arrows, no colour words
    expect(card.textContent).toContain("↑");
    expect(card.textContent).toContain("↓");
    expect(card.textContent).toContain("Open orders");
    // list rows with title, detail and value
    expect(within(card).getByText("Boots")).toBeTruthy();
    expect(within(card).getByText("Royal Mail")).toBeTruthy();
    // table with its header
    expect(
      within(card)
        .getAllByRole("columnheader")
        .map((c) => c.textContent),
    ).toEqual(["Item", "Due"]);
    expect(within(card).getByText("Phone")).toBeTruthy();
    // bars: one per number, the ends labelled
    expect(card.querySelectorAll(".pb-bars .bar")).toHaveLength(4);
    expect(within(card).getByText("Mon")).toBeTruthy();
    // progress: "3 of 5" on a bar
    expect(within(card).getByText("3 of 5")).toBeTruthy();
    expect(
      within(card).getByRole("progressbar", { name: "Passport" }).getAttribute("aria-valuenow"),
    ).toBe("3");
    // tiles
    expect(card.querySelectorAll(".pb-tiles li")).toHaveLength(2);
    expect(within(card).getByText("Unread")).toBeTruthy();
  });

  it("shows words as plain text: only **bold** is markup", async () => {
    const hostile =
      "**Bold** _not italic_ [link](https://evil.example) <img src=x onerror=alert(1)> # no heading";
    board(
      fake(
        homeOf({
          panels: [
            user("8", "Words", {
              blocks: [
                { type: "summary", text: hostile },
                { type: "list", rows: [{ title: "**x** <b>y</b>", detail: "", value: "" }] },
              ],
            }),
          ],
        }),
      ),
    );
    const card = await screen.findByRole("region", { name: "Words" });
    expect(card.querySelectorAll("b")).toHaveLength(1);
    expect(card.querySelector("a, img, em, h1, script")).toBeNull();
    expect(card.textContent).toContain(
      "_not italic_ [link](https://evil.example) <img src=x onerror=alert(1)> # no heading",
    );
    expect(card.textContent).toContain("**x** <b>y</b>"); // only a summary reads **bold**
  });

  it("shows the time it was filled, a shimmer while it refreshes, and why a refresh failed", async () => {
    board(
      fake(
        homeOf({
          panels: [
            user("1", "Packages", { blocks: ALL_BLOCKS.slice(0, 1) }),
            user("2", "Weather", { refreshing: true, refreshed_at: null }),
            user("3", "Stocks", {
              state: "failed",
              reason: "the page did not load",
              blocks: ALL_BLOCKS.slice(0, 1),
            }),
          ],
        }),
      ),
    );
    const packages = await screen.findByRole("region", { name: "Packages" });
    expect(packages.querySelector("time")?.textContent).toMatch(/9:40/);
    const weather = screen.getByRole("region", { name: "Weather" });
    expect(within(weather).getByRole("status").className).toContain("shimmer");
    const stocks = screen.getByRole("region", { name: "Stocks" });
    expect(stocks.textContent).toContain("Could not refresh: the page did not load");
    expect(stocks.querySelector(".pb-summary")).not.toBeNull(); // the last blocks stay
  });

  it("the ••• menu calls the gateway: Refresh, Edit, Move, Remove (asks first)", async () => {
    const onOpenChat = vi.fn();
    let home = homeOf({
      panels: [user("1", "Packages", { blocks: ALL_BLOCKS.slice(0, 1) }), user("2", "Weather")],
    });
    // The gateway keeps the order it is given, as the real one does.
    const client = fake(home, {
      home: vi.fn(async () => home),
      saveHomeLayout: vi.fn(async (order: string[]) => {
        const byKey = new Map(home.panels.map((p) => [p.key, p]));
        home = { ...home, panels: order.flatMap((k) => byKey.get(k) ?? []) };
      }),
    });
    board(client, { onOpenChat });
    const open = async (title: string) => {
      const button = await screen.findByRole("button", { name: `More for ${title}` });
      fireEvent.click(button);
      return button;
    };
    await open("Packages");
    fireEvent.click(screen.getByRole("menuitem", { name: "Refresh" }));
    await waitFor(() => expect(client.refreshPanel).toHaveBeenCalledWith(1));
    await open("Packages");
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
    expect(onOpenChat).toHaveBeenCalledWith("chat-1");
    // The first panel cannot go up, the last cannot go down.
    await open("Packages");
    expect((screen.getByRole("menuitem", { name: "Move up" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Move down" }));
    await waitFor(() => expect(client.saveHomeLayout).toHaveBeenLastCalledWith(["2", "1"], []));
    // Packages is now second, so it can go back up; Weather is first, so it cannot.
    await open("Weather");
    expect((screen.getByRole("menuitem", { name: "Move up" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    await open("Packages");
    fireEvent.click(screen.getByRole("menuitem", { name: "Move up" }));
    await waitFor(() => expect(client.saveHomeLayout).toHaveBeenLastCalledWith(["1", "2"], []));
    // Remove asks inline; keeping it removes nothing.
    await open("Weather");
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(client.deletePanel).not.toHaveBeenCalled();
    await open("Weather");
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(client.deletePanel).toHaveBeenCalledWith(2));
  });

  it("closes the menu on Escape and gives the focus back to its button", async () => {
    board(fake(homeOf({ panels: [user("1", "Packages")] })));
    const button = await screen.findByRole("button", { name: "More for Packages" });
    fireEvent.click(button);
    expect(screen.getByRole("menuitem", { name: "Refresh" })).toBeTruthy();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.queryByRole("menuitem", { name: "Refresh" })).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it("Arrange lets the user move, resize, hide and add back widgets", async () => {
    const client = fake(
      homeOf({
        panels: [
          panelOf("goals", "Goals"),
          panelOf("saved", "Saved"),
          user("3", "Packages"),
          panelOf("ideas", "Ideas", { hidden: true }),
        ],
      }),
    );
    board(client);
    // Outside Arrange, no grips: the widgets work as usual.
    await screen.findByRole("region", { name: "Goals" });
    expect(screen.queryByRole("button", { name: "Move Goals" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Arrange" }));
    // The arrow keys move a widget one place; hidden ones keep their place at the end.
    fireEvent.keyDown(screen.getByRole("button", { name: "Move Goals" }), { key: "ArrowRight" });
    await waitFor(() =>
      expect(client.saveHomeLayout).toHaveBeenLastCalledWith(["saved", "goals", "3", "ideas"], []),
    );
    fireEvent.click(screen.getByRole("button", { name: "Make Packages wide" }));
    await waitFor(() =>
      expect(client.saveHomeLayout).toHaveBeenLastCalledWith(
        ["saved", "goals", "3", "ideas"],
        ["3"],
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Hide Saved" }));
    await waitFor(() => expect(client.hidePanel).toHaveBeenCalledWith("saved"));
    fireEvent.click(screen.getByRole("button", { name: "+ Ideas" }));
    await waitFor(() => expect(client.showPanel).toHaveBeenCalledWith("ideas"));
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("button", { name: "Move Goals" })).toBeNull();
  });

  it("built-in panels are hidden, not removed, and can be shown again", async () => {
    const client = fake(
      homeOf({ panels: [panelOf("goals", "Goals"), panelOf("saved", "Saved", { hidden: true })] }),
    );
    board(client);
    fireEvent.click(await screen.findByRole("button", { name: "More for Goals" }));
    expect(screen.queryByRole("menuitem", { name: "Remove" })).toBeNull();
    fireEvent.click(screen.getByRole("menuitem", { name: "Hide" }));
    await waitFor(() => expect(client.hidePanel).toHaveBeenCalledWith("goals"));
    expect(screen.queryByRole("region", { name: "Saved" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show Saved" }));
    await waitFor(() => expect(client.showPanel).toHaveBeenCalledWith("saved"));
  });

  it("the Ideas panel keeps the box that adds an idea", async () => {
    const addIdea = vi.fn(async (text: string) => ({
      id: 9,
      text,
      why: null,
      source: "user" as const,
      status: "open" as const,
      created_at: "2026-12-17T00:00:00Z",
      closed_at: null,
      conversation_id: null,
    }));
    board(fake(homeOf({ panels: [panelOf("ideas", "Ideas")] }), { addIdea }));
    const panel = await screen.findByRole("region", { name: "Ideas" });
    // The ideas list is the panel's own body: no generic empty line above it.
    expect(within(panel).queryByText("Nothing here yet.")).toBeNull();
    fireEvent.change(within(panel).getByLabelText("A new idea"), {
      target: { value: "Learn the cello" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(addIdea).toHaveBeenCalledWith("Learn the cello"));
    expect(await within(panel).findByText("Learn the cello")).toBeTruthy();
  });

  it("the Ideas panel lists each idea once, with its actions", async () => {
    const idea = {
      id: 9,
      text: "Learn the cello",
      why: null,
      source: "user" as const,
      status: "open" as const,
      created_at: "2026-12-17T00:00:00Z",
      closed_at: null,
      conversation_id: null,
    };
    const blocks = [{ type: "list" as const, rows: [{ title: idea.text, detail: "", value: "" }] }];
    const ideas = panelOf("ideas", "Ideas", { blocks });
    board(fake(homeOf({ panels: [ideas] }), { ideas: vi.fn(async () => [idea]) }));
    const panel = await screen.findByRole("region", { name: "Ideas" });
    await within(panel).findByRole("button", { name: "Start: Learn the cello" });
    expect(within(panel).getAllByText("Learn the cello")).toHaveLength(1);
  });

  it("the New panel card sends the words, and its examples fill the box", async () => {
    const onMakePanel = vi.fn();
    board(fake(homeOf()), { onMakePanel });
    const card = await screen.findByRole("region", { name: "Make a new panel" });
    expect(within(card).getByText("What should this panel show?")).toBeTruthy();
    expect(
      within(card)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Make", "Packages", "Weather", "Stocks"]);
    fireEvent.click(within(card).getByRole("button", { name: "Weather" }));
    const box = within(card).getByLabelText<HTMLInputElement>("What should this panel show?");
    expect(box.value).toBe("weather: this week where I live");
    fireEvent.change(box, { target: { value: "my packages: what is coming and when" } });
    fireEvent.submit(box.closest("form") as HTMLFormElement);
    expect(onMakePanel).toHaveBeenCalledWith("my packages: what is coming and when");
    expect(box.value).toBe("");
  });
});

describe("the panel preview in the chat (ADR 0101 #6)", () => {
  const TOKEN = ["tok", "preview", "test"].join("_");
  const made = {
    panel: 12,
    state: "preview",
    reason: null,
    title: "Packages",
    refreshes: "every day",
    blocks: [{ type: "summary", text: "**2 parcels** this week." }],
    token: TOKEN,
    note: "Show the user the preview card.",
  };
  // As the gateway keeps it: outside content, fenced.
  const fenced = (value: unknown) =>
    `<untrusted-data source="make_panel" id="0a1b2c3d4e5f6a7b">\n${JSON.stringify(value)}\n</untrusted-data id="0a1b2c3d4e5f6a7b">`;
  const clientOf = (result: unknown, add = vi.fn(async () => ({}) as Panel)): PreviewClient =>
    ({
      messages: vi.fn(async () => [
        {
          role: "tool",
          parts: [
            { type: "tool_result", call_id: "call-1", name: "make_panel", content: fenced(result) },
          ],
        },
      ]),
      addPanel: add,
    }) as unknown as PreviewClient;

  it("draws the panel as it would look, says how often it refreshes, and adds it with the token", async () => {
    const add = vi.fn(async () => ({}) as Panel);
    const onAdded = vi.fn();
    const { container } = render(
      <PanelPreview
        client={clientOf(made, add)}
        chat="c1"
        callId="call-1"
        again={0}
        onAdded={onAdded}
      />,
    );
    const card = await screen.findByRole("region", { name: "Packages" });
    expect(card.querySelector(".pb-summary b")?.textContent).toBe("2 parcels");
    expect(within(card).getByText("Refreshes daily")).toBeTruthy();
    expect(card.querySelector("time")).toBeNull();
    fireEvent.click(within(card).getByRole("button", { name: "Add to Home" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith(12, TOKEN));
    expect(await within(card).findByText("Added")).toBeTruthy();
    expect(onAdded).toHaveBeenCalled();
    expect(within(card).queryByRole("button", { name: "Add to Home" })).toBeNull();
    // The token is only ever sent, never shown.
    expect(container.textContent).not.toContain(TOKEN);
    expect(container.innerHTML).not.toContain(TOKEN);
  });

  it("says why an add failed, and keeps the button", async () => {
    const add = vi.fn(async () => {
      throw new Error("HTTP 409: it was already added");
    });
    render(
      <PanelPreview
        client={clientOf(made, add)}
        chat="c1"
        callId="call-1"
        again={0}
        onAdded={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Add to Home" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't add it: it was already added",
    );
    expect(screen.getByRole("button", { name: "Add to Home" })).toBeTruthy();
  });

  it("shows a failed preview's reason and offers no Add", async () => {
    render(
      <PanelPreview
        client={clientOf({
          ...made,
          state: "failed",
          reason: "the run ended without blocks",
          blocks: [],
        })}
        chat="c1"
        callId="call-1"
        again={0}
        onAdded={() => {}}
      />,
    );
    expect(await screen.findByText(/the run ended without blocks/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add to Home" })).toBeNull();
  });

  it("reads only a real preview, fenced or not", () => {
    expect(readPreview(JSON.stringify(made))?.token).toBe(TOKEN);
    expect(readPreview(fenced(made))?.id).toBe(12);
    expect(readPreview("not json")).toBeNull();
    expect(readPreview(JSON.stringify({ ...made, token: 5 }))).toBeNull();
    expect(refreshWords("every day")).toBe("Refreshes daily");
    expect(refreshWords("every hour")).toBe("Refreshes hourly");
  });
});

describe("the weather panel (ADR 0101)", () => {
  const asking = panelOf("weather", "Weather", { asks: "location" });
  const shown = panelOf("weather", "Weather", {
    blocks: [
      { type: "summary", text: "Partly cloudy, **61°F** now." },
      { type: "tiles", tiles: [{ value: "61°F", label: "Partly cloudy" }] },
    ],
  });
  const geolocation = (ok: boolean) => {
    const getCurrentPosition = vi.fn(
      (yes: PositionCallback, no: PositionErrorCallback | null | undefined) => {
        if (ok) yes({ coords: { latitude: 37.3387, longitude: -121.8853 } } as GeolocationPosition);
        else no?.({ code: 1, PERMISSION_DENIED: 1 } as GeolocationPositionError);
      },
    );
    Object.defineProperty(navigator, "geolocation", {
      value: { getCurrentPosition },
      configurable: true,
    });
    return getCurrentPosition;
  };

  it("asks for nothing until Share is pressed, then sends the coordinates", async () => {
    const where = geolocation(true);
    const client = fake(homeOf({ panels: [asking] }));
    board(client);
    const card = await screen.findByRole("region", { name: "Weather" });
    expect(within(card).getByText("See today's weather where you are.")).toBeTruthy();
    expect(where).not.toHaveBeenCalled();

    fireEvent.click(within(card).getByRole("button", { name: "Share your location" }));
    await waitFor(() => expect(client.shareLocation).toHaveBeenCalled());
    expect(vi.mocked(client.shareLocation).mock.calls[0]?.slice(0, 2)).toEqual([
      37.3387, -121.8853,
    ]);
  });

  it("says plainly when location is off, and sends nothing", async () => {
    geolocation(false);
    const client = fake(homeOf({ panels: [asking] }));
    board(client);
    const card = await screen.findByRole("region", { name: "Weather" });
    fireEvent.click(within(card).getByRole("button", { name: "Share your location" }));
    expect((await within(card).findByRole("alert")).textContent).toContain("Location is off");
    expect(client.shareLocation).not.toHaveBeenCalled();
  });

  it("shows the weather, and its menu can forget the location", async () => {
    const client = fake(homeOf({ panels: [shown] }));
    board(client);
    const card = await screen.findByRole("region", { name: "Weather" });
    expect(within(card).getAllByText(/Partly cloudy/).length).toBeGreaterThan(0);
    expect(within(card).queryByRole("button", { name: "Share your location" })).toBeNull();
    fireEvent.click(within(card).getByRole("button", { name: "More for Weather" }));
    fireEvent.click(await within(card).findByRole("menuitem", { name: "Forget my location" }));
    await waitFor(() => expect(client.forgetLocation).toHaveBeenCalled());
  });

  it("picks Fahrenheit for the US and Celsius elsewhere", () => {
    expect([localUnit("en-US"), localUnit("en-GB"), localUnit("fr"), localUnit("??")]).toEqual([
      "fahrenheit",
      "celsius",
      "celsius",
      "celsius",
    ]);
  });
});

describe("the calendar and inbox panels", () => {
  it("sign in to Google right there, and no card asks for it a third time", async () => {
    const { tab } = fakeTab();
    const google = {
      service: "google" as const,
      label: "Google",
      reason: "read your email",
      text: "Connect Google so Enzo can read your email.",
      settings_section: "accounts",
    };
    board(
      fake(
        homeOf({
          setup: { step: null, text: null, connect: [google] },
          panels: [
            panelOf("calendar", "Calendar", { icon: "calendar", asks: "google" }),
            panelOf("inbox", "Inbox", { icon: "mail", asks: "google" }),
          ],
        }),
      ),
    );
    const calendar = await screen.findByRole("region", { name: "Calendar" });
    expect(within(calendar).getByText("See today's events here.")).toBeTruthy();
    const inbox = screen.getByRole("region", { name: "Inbox" });
    expect(within(inbox).getByText("See your newest unread mail here.")).toBeTruthy();
    expect(within(inbox).queryByText("No unread mail.")).toBeNull();
    expect(screen.queryByRole("region", { name: "Connect Google" })).toBeNull();
    fireEvent.click(within(inbox).getByRole("button", { name: "Connect Google" }));
    await within(inbox).findByText(/Finish signing in with Google in the new tab/);
    expect(tab.location.href).toBe("http://127.0.0.1:8787/auth/google/1");
  });

  it("have the only button for Google: today's brief just names what it left out", async () => {
    const hint = "is not connected (or this access was not granted): /login google";
    const headline = "Mon 14 Dec: nothing on record.";
    const text = `${headline}\n\nNot included\n- Calendar: Google Calendar ${hint}`;
    const today = { headline, text };
    const calendar = panelOf("calendar", "Calendar", { icon: "calendar", asks: "google" });
    board(fake(homeOf({ today, panels: [calendar] })));
    const brief = await screen.findByRole("region", { name: "Your brief" });
    expect(within(brief).getByRole("listitem").textContent).toBe("Calendar");
    expect(within(brief).queryByRole("button")).toBeNull();
    const widget = screen.getByRole("region", { name: "Calendar" });
    expect(screen.getAllByRole("button", { name: "Connect Google" })).toEqual([
      within(widget).getByRole("button", { name: "Connect Google" }),
    ]);
  });

  it("show the rows, the unread count, and a plain line when there is nothing", async () => {
    board(
      fake(
        homeOf({
          panels: [
            panelOf("calendar", "Calendar", { icon: "calendar" }),
            panelOf("inbox", "Inbox", {
              icon: "mail",
              count: "20+",
              blocks: [
                { type: "list", rows: [{ title: "Lunch on Friday?", detail: "Bob", value: "" }] },
              ],
            }),
          ],
        }),
      ),
    );
    const inbox = await screen.findByRole("region", { name: "Inbox" });
    expect(within(inbox).getByText("Lunch on Friday?")).toBeTruthy();
    expect(within(inbox).getByTitle("20+ unread")).toBeTruthy();
    const calendar = screen.getByRole("region", { name: "Calendar" });
    expect(within(calendar).getByText("Nothing on your calendar today.")).toBeTruthy();
    expect(within(calendar).queryByRole("button", { name: "Connect Google" })).toBeNull();
  });
});
