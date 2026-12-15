import { describe, expect, it, mock } from "bun:test";
import type { FoundFile } from "@enzo/sdk";
import { act } from "react";
import { fakeClient, gone, screen, sender, settle, type, until } from "./testing.tsx";

const PLAN: FoundFile[] = [
  { path: "Documents/plan.docx", where: "Enzo folder" },
  { path: "notes/plan.md", where: "Enzo folder" },
];

const finder = (files: FoundFile[] = PLAN) => mock(async (_q: string) => files);

describe("@ file references (EZ-08)", () => {
  it("lists the files found after @ and attaches the chosen one when sent", async () => {
    const findFiles = finder();
    const send = sender();
    await using s = await screen(fakeClient({ findFiles, send }));
    await type(s, "summarize @pl");
    const shown = await until(s, "@notes/plan.md");
    expect(shown).toContain("@Documents/plan.docx");
    expect(shown).toContain("Enzo folder");
    expect(shown).toContain("tab or enter add");
    expect(findFiles).toHaveBeenLastCalledWith("pl");
    await act(async () => s.mockInput.pressEnter()); // picks the first file, does not send
    await until(s, "summarize @Documents/plan.docx");
    expect(send).not.toHaveBeenCalled();
    await act(async () => s.mockInput.pressEnter());
    await settle(s, 50);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0]?.[1]).toBe(
      "summarize @Documents/plan.docx\n\nAttached: Documents/plan.docx",
    );
  });

  it("sends an @word that matches nothing as typed", async () => {
    const send = sender();
    await using s = await screen(fakeClient({ findFiles: finder([]), send }));
    await type(s, "ping @nobody");
    await settle(s, 200);
    await act(async () => s.mockInput.pressEnter());
    await settle(s, 50);
    expect(send.mock.calls[0]?.[1]).toBe("ping @nobody");
  });

  it("drops a chosen file the message no longer names", async () => {
    const send = sender();
    await using s = await screen(fakeClient({ findFiles: finder(), send }));
    await type(s, "@pl");
    await until(s, "@notes/plan.md");
    await act(async () => s.mockInput.pressKey("TAB"));
    await until(s, "❯ @Documents/plan.docx");
    await act(async () => {
      for (let i = 0; i < "@Documents/plan.docx ".length; i++) s.mockInput.pressBackspace();
      await s.mockInput.typeText("hello");
      s.mockInput.pressEnter();
    });
    await settle(s, 50);
    expect(send.mock.calls[0]?.[1]).toBe("hello");
  });

  it("never shows the list for older words while newer ones are searched", async () => {
    const findFiles = mock((q: string) =>
      q === "pl" ? Promise.resolve(PLAN) : new Promise<FoundFile[]>(() => {}),
    );
    const send = sender();
    await using s = await screen(fakeClient({ findFiles, send }));
    await type(s, "@pl");
    await until(s, "@notes/plan.md");
    await type(s, "x");
    await gone(s, "@notes/plan.md");
    await act(async () => s.mockInput.pressEnter());
    await settle(s, 50);
    expect(send.mock.calls[0]?.[1]).toBe("@plx");
  });

  it("keeps / for commands: no file search for a slash", async () => {
    const findFiles = finder();
    await using s = await screen(fakeClient({ findFiles }));
    await type(s, "/mem");
    await until(s, "/memory");
    await settle(s, 200);
    expect(findFiles).not.toHaveBeenCalled();
  });
});
