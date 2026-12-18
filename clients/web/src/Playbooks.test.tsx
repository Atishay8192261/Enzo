import type { PlaybooksClient } from "@enzo/chat";
import type { Playbook, PlaybookText } from "@enzo/sdk";
import { GatewayError } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Playbooks, whenWords } from "./Playbooks.tsx";

afterEach(cleanup);

const FIX: Playbook = {
  name: "fix-code",
  title: "Working on code",
  when: "the user wants a bug fixed",
  source: "built-in",
  replaces_builtin: false,
  location: null,
  problem: null,
};
const DIGEST: Playbook = {
  name: "weekly-digest",
  title: "Weekly inbox digest",
  when: "every Sunday",
  source: "yours",
  replaces_builtin: false,
  location: "~/.config/enzo/skills/weekly-digest.md",
  problem: null,
};
const FILE = "title: Working on code\nwhen: the user wants a bug fixed\n---\n## Steps\n1. Read";

function fake(playbooks: Playbook[], more: Partial<PlaybooksClient> = {}): PlaybooksClient {
  return {
    playbooks: vi.fn(async () => ({ folder: "~/.config/enzo/skills", playbooks })),
    playbook: vi.fn(async (name: string) => {
      const p = playbooks.find((b) => b.name === name);
      if (!p) throw new Error("not in this test");
      return { ...p, text: FILE, seen: p.source === "yours" ? "seen-1" : null };
    }),
    savePlaybook: vi.fn(),
    openPlaybook: vi.fn(),
    deletePlaybook: vi.fn(async () => {}),
    ...more,
  };
}

const opened = async (title: string) => {
  fireEvent.click(await screen.findByRole("button", { name: `Open ${title}` }));
  return screen.findByText(/## Steps/);
};

describe("Playbooks (ADR 0050)", () => {
  it("lists yours and the built-in ones, and says why a broken one is not followed", async () => {
    const broken = { ...DIGEST, title: null, problem: "it has no steps to check the work" };
    render(<Playbooks client={fake([FIX, broken])} />);
    expect(await screen.findByText("Working on code")).toBeTruthy();
    expect(screen.getByText("When you want a bug fixed")).toBeTruthy();
    expect(screen.getByText("Not followed: it has no steps to check the work")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open weekly-digest" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Not followed: it has no steps to check the work",
    );
  });

  it("edits a copy of a built-in one, sending exactly what the user typed and saw", async () => {
    const saved: PlaybookText = {
      ...FIX,
      source: "yours",
      replaces_builtin: true,
      text: "new",
      seen: "s2",
    };
    const savePlaybook = vi.fn(async () => saved);
    render(<Playbooks client={fake([FIX], { savePlaybook })} />);
    await opened("Working on code");
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull(); // a built-in stays
    fireEvent.click(screen.getByRole("button", { name: "Edit a copy" }));
    expect(screen.getByText(/your own copy; the built-in one stays/)).toBeTruthy();
    const box = screen.getByRole("textbox", { name: "The playbook “Working on code”" });
    expect((box as HTMLTextAreaElement).value).toBe(FILE);
    fireEvent.change(box, { target: { value: `${FILE}\n2. Run the tests` } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved. Enzo follows it from your next message.");
    expect(savePlaybook).toHaveBeenCalledWith("fix-code", `${FILE}\n2. Run the tests`, null);
    expect(screen.getByText("new")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy(); // now it is yours
  });

  it("keeps the user's words and says why when a save is refused", async () => {
    const savePlaybook = vi.fn(async () => {
      throw new GatewayError(
        "/playbooks/weekly-digest failed: HTTP 409: the playbook weekly-digest changed after you saw it; nothing was saved",
        409,
      );
    });
    render(<Playbooks client={fake([DIGEST], { savePlaybook })} />);
    await opened("Weekly inbox digest");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "my careful words" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "the playbook weekly-digest changed after you saw it; nothing was saved",
    );
    expect(savePlaybook).toHaveBeenCalledWith("weekly-digest", "my careful words", "seen-1");
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("my careful words");
  });

  it("deletes the user's own playbook only after a yes; keeping it is a choice", async () => {
    const client = fake([DIGEST, FIX]);
    render(<Playbooks client={client} />);
    await opened("Weekly inbox digest");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete “Weekly inbox digest” for good?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
    expect(client.deletePlaybook).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await screen.findByText("Deleted “Weekly inbox digest”.");
    expect(client.deletePlaybook).toHaveBeenCalledWith("weekly-digest", "seen-1");
    expect(screen.getByRole("heading", { name: "Playbooks" })).toBeTruthy(); // back to the list
  });

  it("a delete confirmed on a file changed meanwhile is refused and the new file shown", async () => {
    let text = FILE;
    const client = fake([DIGEST], {
      playbook: vi.fn(async () => ({ ...DIGEST, text, seen: text === FILE ? "seen-1" : "seen-2" })),
      deletePlaybook: vi.fn(async () => {
        throw new GatewayError(
          "/playbooks/weekly-digest failed: HTTP 409: the playbook weekly-digest changed after you saw it; nothing was deleted",
          409,
        );
      }),
    });
    render(<Playbooks client={client} />);
    await opened("Weekly inbox digest");
    text = `${FILE}\n2. Added in my editor`;
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "the playbook weekly-digest changed after you saw it; nothing was deleted",
    );
    expect(client.deletePlaybook).toHaveBeenCalledWith("weekly-digest", "seen-1");
    expect(screen.getByText(/Added in my editor/)).toBeTruthy(); // asked again over this one
    expect(screen.queryByText("Delete “Weekly inbox digest” for good?")).toBeNull();
  });

  it("leaving the editor with changes asks first; untouched, it just goes back", async () => {
    render(<Playbooks client={fake([DIGEST])} />);
    await opened("Weekly inbox digest");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "← All playbooks" }));
    expect(await screen.findByRole("heading", { name: "Playbooks" })).toBeTruthy();
    await opened("Weekly inbox digest");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "my careful words" } });
    fireEvent.click(screen.getByRole("button", { name: "← All playbooks" }));
    expect(screen.getByText("Discard your changes?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("my careful words");
    fireEvent.click(screen.getByRole("button", { name: "← All playbooks" }));
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(await screen.findByRole("heading", { name: "Playbooks" })).toBeTruthy();
  });

  it("deleting a copy of a built-in one goes back to the built-in one", async () => {
    const copy = { ...FIX, source: "yours" as const, replaces_builtin: true };
    let current: Playbook = copy;
    const client = fake([copy], {
      playbook: vi.fn(async () => ({ ...current, text: FILE, seen: null })),
      deletePlaybook: vi.fn(async () => {
        current = FIX;
      }),
    });
    render(<Playbooks client={client} />);
    await opened("Working on code");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete your copy and go back to the built-in one?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await screen.findByText("Deleted your copy: Enzo follows the built-in one again.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit a copy" })).toBeTruthy());
  });
  it("words a playbook's trigger for the user, not for the model", () => {
    expect(whenWords("the user wants a bug fixed in one of their own code projects")).toBe(
      "When you want a bug fixed in one of your own code projects",
    );
    expect(whenWords("the user asks to research something, or types /research")).toBe(
      "When you ask to research something, or type /research",
    );
    expect(whenWords("every Sunday")).toBe("Every Sunday");
  });
});
