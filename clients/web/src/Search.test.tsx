import type { ChatFound, LibraryItem } from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Marked, type SearchClient, SearchOverlay, sideOf, useSearchShortcut } from "./Search.tsx";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const found = (id: string, title: string, line: string): ChatFound => ({
  id,
  title,
  when: "2026-12-10T09:00:00Z",
  line,
});
const item = (id: number, title: string): LibraryItem => ({
  id,
  path: `Documents/${title}.md`,
  title,
  kind: "document",
  origin: "marked",
  conversation_id: null,
  chat: null,
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-02T09:00:00Z",
  location: `~/Enzo/Documents/${title}.md`,
  bytes: 10,
  media_type: "text/markdown",
});

function setup(over: { chats?: ChatFound[]; saved?: LibraryItem[] } = {}) {
  const client = {
    searchConversations: vi.fn(async () => ({ results: over.chats ?? [], by_meaning: true })),
    library: vi.fn(async () => ({ items: over.saved ?? [], folder: "~/Enzo", by_meaning: true })),
    file: vi.fn(),
    libraryText: vi.fn(async () => ({
      item: item(1, "Bike manual"),
      text: "Lock code is in the drawer.",
      truncated: false,
      pages: null,
    })),
  } as unknown as SearchClient & {
    searchConversations: ReturnType<typeof vi.fn>;
    library: ReturnType<typeof vi.fn>;
  };
  const onOpenChat = vi.fn();
  const onClose = vi.fn();
  render(<SearchOverlay client={client} onOpenChat={onOpenChat} onClose={onClose} />);
  const box = screen.getByRole("combobox", { name: "Search" }) as HTMLInputElement;
  const type = async (value: string, wait = 200) => {
    fireEvent.change(box, { target: { value } });
    await act(async () => void (await vi.advanceTimersByTimeAsync(wait)));
  };
  return { client, onOpenChat, onClose, box, type };
}

describe("the search overlay", () => {
  it("is focused, shows nothing before typing, and waits 200ms before asking", async () => {
    const { client, box, type } = setup();
    expect(document.activeElement).toBe(box);
    expect(screen.queryByRole("listbox")).toBeNull();
    await type("bike", 199);
    expect(client.searchConversations).not.toHaveBeenCalled();
    await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
    expect(client.searchConversations).toHaveBeenCalledWith("bike");
    expect(client.library).toHaveBeenCalledWith("bike");
  });

  it("ignores a stale answer", async () => {
    const slot: { first: (v: unknown) => void } = { first: () => {} };
    const { client, type } = setup({ chats: [found("b", "Second", "Enzo: second")] });
    client.searchConversations.mockImplementationOnce(
      () =>
        new Promise((r) => {
          slot.first = r;
        }),
    );
    await type("one");
    await type("two");
    await act(async () => {
      slot.first({ results: [found("a", "First", "Enzo: first")], by_meaning: true });
    });
    expect(screen.queryByText("First")).toBeNull();
    expect(screen.getByText("Second")).toBeTruthy();
  });

  it("groups Top hit, Messages and Saved, with the match in bold and the side kept", async () => {
    const { type } = setup({
      chats: [
        found("a", "Bike lock", "Enzo: The bike code is 4417"),
        found("b", "Trip", "You: bike rental in Lisbon"),
      ],
      saved: [item(1, "Bike manual")],
    });
    await type("bike");
    expect(screen.getByRole("region", { name: "Top hit" })).toBeTruthy();
    const messages = screen.getByRole("region", { name: "Messages" });
    expect(within(messages).getByText("Trip")).toBeTruthy();
    const saved = screen.getByRole("region", { name: "Saved" });
    expect(within(saved).getByText("manual", { exact: false })).toBeTruthy();
    const bold = within(messages).getAllByText("bike")[0] as HTMLElement;
    expect(bold.tagName).toBe("STRONG");
    expect(within(messages).getByRole("option", { name: /Trip/ }).className).toContain("right");
    expect(
      within(screen.getByRole("region", { name: "Top hit" })).getByRole("option").className,
    ).toContain("left");
  });

  it("shows markup in a query as text", async () => {
    const { type } = setup({ chats: [found("a", "Tags", "Enzo: use <b> for bold")] });
    await type("<b>");
    const strong = document.querySelector(".search-row strong") as HTMLElement;
    expect(strong.textContent).toBe("<b>");
    expect(document.querySelector(".search-row b")).toBeNull();
  });

  it("says when nothing matches", async () => {
    const { type } = setup();
    await type("zzz");
    expect(screen.getByRole("status").textContent).toContain("Nothing found");
  });

  it("moves with the arrow keys and opens the chat on Enter", async () => {
    const { box, type, onOpenChat } = setup({
      chats: [found("a", "One", "Enzo: x"), found("b", "Two", "Enzo: x")],
    });
    await type("x");
    expect(screen.getAllByRole("option")[0]?.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(box, { key: "ArrowDown" });
    expect(screen.getAllByRole("option")[1]?.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(box, { key: "ArrowUp" });
    fireEvent.keyDown(box, { key: "ArrowUp" });
    expect(screen.getAllByRole("option")[1]?.getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onOpenChat).toHaveBeenCalledWith("b");
  });

  it("opens a chat on click, clears, and closes on Escape or the backdrop", async () => {
    const { box, type, onOpenChat, onClose } = setup({ chats: [found("a", "One", "Enzo: x")] });
    await type("x");
    fireEvent.click(screen.getByRole("option", { name: /One/ }));
    expect(onOpenChat).toHaveBeenCalledWith("a");
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(box.value).toBe("");
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Close the search" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("Escape leaves an open file first, then closes the search", async () => {
    const { type, onClose, box } = setup({ saved: [item(1, "Bike manual")] });
    await type("bike");
    fireEvent.click(screen.getByRole("option", { name: /Bike manual/ }));
    await act(async () => void (await vi.advanceTimersByTimeAsync(0)));
    expect(screen.getByRole("heading", { name: "Bike manual" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Bike manual" })).toBeNull();
    expect(screen.getByRole("combobox", { name: "Search" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(box).toBeTruthy();
  });
});

function Probe({ open }: { open: () => void }) {
  useSearchShortcut(open);
  return null;
}

describe("search helpers", () => {
  it("bolds hits without case and escapes the query", () => {
    const { container } = render(<Marked text="a.b A.B axb" query="a.b" />);
    expect([...container.querySelectorAll("strong")].map((s) => s.textContent)).toEqual([
      "a.b",
      "A.B",
    ]);
  });
  it("reads the side from the line", () => {
    expect(sideOf("You: hi")).toEqual({ side: "right", text: "hi" });
    expect(sideOf("Enzo: hi").side).toBe("left");
    expect(sideOf("plain")).toEqual({ side: "left", text: "plain" });
  });
  it("Ctrl+K and Cmd+K ask to open", () => {
    const open = vi.fn();
    render(<Probe open={open} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    fireEvent.keyDown(window, { key: "k" });
    expect(open).toHaveBeenCalledTimes(2);
  });
});
