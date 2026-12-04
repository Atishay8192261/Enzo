import { describe, expect, it, mock } from "bun:test";
import type { Playbook } from "@enzo/sdk";
import { arrow, enter, fakeClient, gone, press, screen, until } from "./testing.tsx";

const MINE: Playbook = {
  name: "weekly-digest",
  title: "Weekly inbox digest",
  when: "the user asks for the week's email",
  source: "yours",
  replaces_builtin: false,
  location: "~/.config/enzo/skills/weekly-digest.md",
  problem: null,
};
const FIX: Playbook = {
  name: "fix-code",
  title: "Working on code",
  when: "code",
  source: "built-in",
  replaces_builtin: false,
  location: null,
  problem: null,
};
const LIST = { folder: "~/.config/enzo/skills", playbooks: [MINE, FIX] };

describe("/playbooks (ADR 0050)", () => {
  it("lists yours and the built-in ones, and shows one", async () => {
    const client = fakeClient({
      playbooks: async () => LIST,
      playbook: async () => ({
        ...MINE,
        text: "title: Weekly inbox digest\n---\n## Steps\n1. Search",
        seen: "abc",
      }),
    });
    await using s = await screen(client, { height: 40 });
    await enter(s, "/playbooks");
    const list = await until(s, "Your playbooks (~/.config/enzo/skills):");
    expect(list).toContain("• weekly-digest: Weekly inbox digest");
    expect(list).toContain("Built in (read-only; edit one to make your own copy):");
    expect(list).toContain("• fix-code: Working on code");
    await enter(s, "/playbooks show weekly-digest");
    const shown = await until(s, "1. Search");
    expect(shown).toContain("Yours, in ~/.config/enzo/skills/weekly-digest.md");
  });

  it("edit opens the user's own file and says where it is", async () => {
    const openPlaybook = mock(async (name: string) => ({
      location: `~/.config/enzo/skills/${name}.md`,
      opened: true,
    }));
    await using s = await screen(fakeClient({ openPlaybook }), { height: 30 });
    await enter(s, "/playbooks edit fix-code");
    const out = await until(s, "Opened in your editor:");
    expect(out).toContain("~/.config/enzo/skills/fix-code.md");
    expect(openPlaybook).toHaveBeenCalledWith("fix-code");
  });

  it("deletes the user's own playbook only after a yes; keeping it is first", async () => {
    const deletePlaybook = mock(async (_name: string) => {});
    const client = fakeClient({
      playbook: async () => ({ ...MINE, text: "", seen: "abc" }),
      deletePlaybook,
    });
    await using s = await screen(client, { height: 30 });
    await enter(s, "/playbooks delete weekly-digest");
    await until(s, "Delete this playbook?");
    await press(s, "RETURN"); // keep it
    await gone(s, "Delete this playbook?");
    expect(deletePlaybook).not.toHaveBeenCalled();
    await enter(s, "/playbooks delete weekly-digest");
    await until(s, "Delete this playbook?");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Deleted your playbook weekly-digest.");
    expect(deletePlaybook).toHaveBeenCalledWith("weekly-digest");
  });

  it("a built-in one can't be deleted", async () => {
    await using s = await screen(fakeClient(), { height: 30 });
    await enter(s, "/playbooks delete fix-code");
    await until(s, "fix-code is built in: it can't be deleted.");
  });
});
