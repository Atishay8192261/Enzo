import type { TrashClient } from "@enzo/chat";
import type { TrashedChat } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SETTINGS_GROUPS } from "./Settings.tsx";
import { DeletedChats } from "./Trash.tsx";

afterEach(cleanup);

const chat = (id: string, title: string | null): TrashedChat => ({
  id,
  title,
  brain: "fast",
  created_at: "2026-12-20T10:00:00Z",
  last_active: "2026-12-20T10:00:00Z",
  messages: 2,
  pinned: false,
  trashed_at: "2026-12-21T10:00:00Z",
});

function fake(chats: TrashedChat[], more: Partial<TrashClient> = {}): TrashClient {
  let left = [...chats];
  return {
    trashedConversations: vi.fn(async () => left),
    restoreConversation: vi.fn(async (id: string) => {
      left = left.filter((c) => c.id !== id);
    }),
    deleteForever: vi.fn(async (id: string) => {
      left = left.filter((c) => c.id !== id);
      return 1;
    }),
    emptyTrash: vi.fn(async () => {
      const n = left.length;
      left = [];
      return n;
    }),
    ...more,
  };
}

describe("Deleted chats (ADR 0018)", () => {
  it("is a section of Settings", () => {
    expect(SETTINGS_GROUPS.flat()).toContain("Deleted chats");
  });

  it("lists the trash and brings a chat back", async () => {
    const client = fake([chat("c1", "Plan my week"), chat("c2", null)]);
    render(<DeletedChats client={client} />);
    expect(await screen.findByText("Plan my week")).toBeTruthy();
    expect(screen.getByText("Untitled chat")).toBeTruthy();
    // Two short lines, and the whole truth one tap away: a promise it can't keep would mislead.
    expect(screen.getByText(/Delete forever removes a chat for good/).textContent).toContain(
      "Things Enzo made from it stay, and so do earlier backups.",
    );
    expect(screen.getByText("What stays?").closest("details")?.textContent).toContain(
      "privacy rules you set in it for every chat",
    );
    // Two short parts, not one block: what goes, then what stays (read on a phone).
    const parts = [
      ...(screen.getByText("What stays?").closest("details")?.querySelectorAll("p") ?? []),
    ];
    expect(parts.map((p) => p.querySelector("strong")?.textContent)).toEqual(["Gone:", "Stays:"]);
    expect(parts[0]?.textContent).toContain("pictures no other chat shows");
    // Atishay, 2026-12-23: the helpers and workflow runs it started go with it.
    expect(parts[0]?.textContent).toContain("the helpers and workflow runs it started");
    expect(parts[1]?.textContent).not.toContain("helpers");
    expect(parts[1]?.textContent).toContain("and pictures any of these name");
    fireEvent.click(screen.getByRole("button", { name: "Restore Plan my week" }));
    await screen.findByText("Brought back “Plan my week”: it's in your chats again.");
    expect(client.restoreConversation).toHaveBeenCalledWith("c1");
    expect(screen.queryByText("Plan my week")).toBeNull();
  });

  it("asks before deleting one forever; Keep deletes nothing", async () => {
    const client = fake([chat("c1", "Plan my week"), chat("c2", "Gift ideas")]);
    render(<DeletedChats client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Plan my week forever" }));
    expect(screen.getByText("Delete it forever? This can't be undone.")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(client.deleteForever).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete Plan my week forever" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete forever" }));
    await screen.findByText("Deleted “Plan my week” forever.");
    expect(client.deleteForever).toHaveBeenCalledWith("c1");
    expect(client.deleteForever).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Plan my week")).toBeNull();
    expect(screen.getByText("Gift ideas")).toBeTruthy();
  });

  it("asks before emptying the trash, says how many, and shows it empty", async () => {
    const client = fake([chat("c1", "Plan my week"), chat("c2", "Gift ideas")]);
    render(<DeletedChats client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Empty trash" }));
    expect(screen.getByText("Delete all 2 chats forever? This can't be undone.")).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(client.emptyTrash).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Empty trash" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete all forever" }));
    await screen.findByText("Deleted 2 chats forever.");
    expect(client.emptyTrash).toHaveBeenCalledTimes(1);
    expect(screen.getByText("The trash is empty.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Empty trash" })).toBeNull();
  });

  it("says so when the trash is empty, and when it can't be read or emptied", async () => {
    render(<DeletedChats client={fake([])} />);
    expect(await screen.findByText("The trash is empty.")).toBeTruthy();
    cleanup();
    const failing = fake([chat("c1", "Plan my week")], {
      deleteForever: vi.fn(async () => {
        throw new Error("/conversations/trash/c1 failed: HTTP 404: this chat is not in the trash");
      }),
    });
    render(<DeletedChats client={failing} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Plan my week forever" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete forever" }));
    await waitFor(() =>
      expect(screen.getByRole("alert").textContent).toContain("Couldn't delete it"),
    );
  });
});

describe("a deleted chat's unsent draft (case A7)", () => {
  it("goes with Delete forever and with Empty trash", async () => {
    const kept = JSON.stringify({ text: "words", chosen: [], images: [], docs: [] });
    for (const id of ["c1", "c2", "c3"]) localStorage.setItem(`enzo.draft.${id}`, kept);
    localStorage.setItem("enzo.unsent.c1", `[${kept}]`);
    const client = fake([chat("c1", "Plan my week"), chat("c2", "Gift ideas")]);
    render(<DeletedChats client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Plan my week forever" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete forever" }));
    await screen.findByText("Deleted “Plan my week” forever.");
    expect(localStorage.getItem("enzo.draft.c1")).toBeNull();
    expect(localStorage.getItem("enzo.unsent.c1")).toBeNull();
    expect(localStorage.getItem("enzo.draft.c2")).toBe(kept);
    fireEvent.click(screen.getByRole("button", { name: "Empty trash" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete all forever" }));
    await waitFor(() => expect(localStorage.getItem("enzo.draft.c2")).toBeNull());
    expect(localStorage.getItem("enzo.draft.c3")).toBe(kept); // not in the trash: kept
    localStorage.clear();
  });
});
