import { describe, expect, it, mock } from "bun:test";
import type { ImportRow } from "@enzo/sdk";
import { echoOf, importCard } from "./commands.ts";
import { arrow, enter, fakeClient, paste, press, screen, settle, type, until } from "./testing.tsx";

const ANSWER = "- Likes tea [2025-03-02]\n- My key is sk-proj-abc\n- Has a cat\n- Lives in Leeds";
const ROWS: ImportRow[] = [
  {
    n: 1,
    text: "Likes tea",
    kind: "preference",
    mark: null,
    note: null,
    checked: true,
    learned: "2025-03-02",
  },
  {
    n: 2,
    text: "My key is sk-…",
    kind: "fact",
    mark: "secret",
    note: "it looks like a key: never saved",
    checked: false,
    learned: null,
  },
  {
    n: 3,
    text: "Has a cat",
    kind: "fact",
    mark: "duplicate",
    note: "Enzo already has this (#4)",
    checked: false,
    learned: null,
  },
  {
    n: 4,
    text: "Lives in Leeds",
    kind: "about",
    mark: null,
    note: null,
    checked: true,
    learned: null,
  },
];

describe("/memory import (ADR 0064)", () => {
  it("shows the prompt, reads a pasted answer, changes ticks and saves only the ticked", async () => {
    const readImport = mock(async (_source: string, _paste: string) => ROWS);
    const saveImport = mock(async (_s: string, _p: string, _picked: number[]) => ({
      memories: 2,
      people: 0,
      skipped: [],
    }));
    await using s = await screen(fakeClient({ readImport, saveImport }));
    await enter(s, "/memory import");
    await until(s, "List everything you remember about me");
    await type(s, "/memory import ChatGPT ");
    await paste(s, ANSWER);
    await press(s, "RETURN");
    const card = await until(s, "Save these memories?");
    expect(readImport).toHaveBeenCalledWith("ChatGPT", ANSWER);
    expect(card).toContain("✓ 1. Likes tea (2025-03-02)");
    expect(card).toContain("✗ 2. My key is sk-… — it looks like a key: never saved");
    expect(card).toContain("· 3. Has a cat — Enzo already has this (#4)");
    expect(card).not.toContain("sk-proj-abc"); // the paste is never drawn back
    expect(saveImport).not.toHaveBeenCalled(); // nothing is saved by reading
    await press(s, "ESCAPE");
    await enter(s, "/memory import tick 3 2");
    await until(s, "Not changed: 2");
    await until(s, "Yes, save the 3 ticked");
    await press(s, "ESCAPE");
    await enter(s, "/memory import untick 4");
    await until(s, "Yes, save the 2 ticked");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Saved 2 memories.");
    expect(saveImport).toHaveBeenCalledWith("ChatGPT", ANSWER, [1, 3]);
  });

  it("saves nothing on a stray Enter, and says how to paste", async () => {
    const saveImport = mock(async () => ({ memories: 0, people: 0, skipped: [] }));
    const readImport = mock(async () => ROWS);
    await using s = await screen(fakeClient({ readImport, saveImport }));
    await enter(s, "/memory import Claude");
    await until(s, "Paste the answer after the name: /memory import Claude <paste here>");
    await type(s, "/memory import Claude ");
    await paste(s, ANSWER);
    await press(s, "RETURN");
    await until(s, "Save these memories?");
    await press(s, "RETURN"); // the first choice saves nothing
    await until(s, "Saved nothing from the import.");
    expect(saveImport).not.toHaveBeenCalled();
    await enter(s, "/memory import untick 1");
    await until(s, "No import to change");
    expect(await settle(s)).not.toContain("Save these memories?");
  });

  it("never echoes the pasted answer as the command's title", () => {
    expect(echoOf(`/memory import ChatGPT ${ANSWER}`)).toBe("/memory import ChatGPT");
    expect(importCard(ROWS, new Set([1]))).toContain("· 4. Lives in Leeds");
  });
});
