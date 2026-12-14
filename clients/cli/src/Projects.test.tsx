import { describe, expect, it, mock } from "bun:test";
import type { Project } from "@enzo/sdk";
import { diffColor, isDiff } from "./Approval.tsx";
import { enter, fakeClient, screen, until } from "./testing.tsx";
import { COLOR } from "./theme.ts";

const APP: Project = { id: 3, name: "app", folder: "~/code/app", path: "/home/me/code/app" };

describe("/projects (ADR 0041)", () => {
  it("lists the folders Enzo may work in", async () => {
    await using s = await screen(fakeClient({ projects: async () => [APP] }), { height: 40 });
    await enter(s, "/projects");
    const card = await until(s, "Enzo may work in these folders:");
    expect(card).toContain("• app · #3");
    expect(card).toContain("~/code/app");
  });

  it("says which projects have their own notes Enzo follows (EZ-11)", async () => {
    const site: Project = {
      ...APP,
      id: 4,
      name: "site",
      folder: "~/code/site",
      notes: "AGENTS.md",
    };
    await using s = await screen(fakeClient({ projects: async () => [APP, site] }), { height: 40 });
    await enter(s, "/projects");
    const card = await until(s, "• site · #4 · uses AGENTS.md");
    expect(card).toMatch(/• app · #3 +│/); // nothing after it: no notes file there
  });

  it("says how to add one when there is none", async () => {
    await using s = await screen(fakeClient(), { height: 40 });
    await enter(s, "/projects");
    await until(s, "No code projects yet.");
  });

  it("adds a folder with spaces in its name, and removes one by number", async () => {
    const grantProject = mock(async (folder: string) => ({ ...APP, folder }));
    const revokeProject = mock(async (_which: string | number) => APP);
    await using s = await screen(fakeClient({ grantProject, revokeProject }), { height: 40 });
    await enter(s, "/projects add ~/code/my app");
    await until(s, "Enzo may now work in ~/code/my app (#3).");
    expect(grantProject).toHaveBeenCalledWith("~/code/my app");
    await enter(s, "/projects remove 3");
    await until(s, "Enzo no longer works in ~/code/app.");
    expect(revokeProject).toHaveBeenCalledWith("3");
  });

  it("shows why a folder is refused", async () => {
    const grantProject = mock(async (_folder: string): Promise<Project> => {
      throw new Error("Enzo does not work in ~/.ssh: it is a hidden folder or inside one");
    });
    await using s = await screen(fakeClient({ grantProject }), { height: 40 });
    await enter(s, "/projects add ~/.ssh");
    await until(s, "it is a hidden folder or inside one");
  });
});

describe("a diff on an approval card", () => {
  const diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a - b\n+a + b\n context";

  it("is recognised, and plain details are not", () => {
    expect(isDiff(diff)).toBe(true);
    expect(isDiff("Folder: /home/me/code/app\n- not a diff")).toBe(false);
  });

  it("colors added lines green, removed red, headers dim", () => {
    expect(diffColor("+a + b")).toBe(COLOR.ok);
    expect(diffColor("-a - b")).toBe(COLOR.error);
    expect(diffColor("+++ b/x.py")).toBe(COLOR.dim);
    expect(diffColor("--- a/x.py")).toBe(COLOR.dim);
    expect(diffColor("@@ -1 +1 @@")).toBe(COLOR.accent);
    expect(diffColor(" context")).toBe(COLOR.dim);
  });
});
