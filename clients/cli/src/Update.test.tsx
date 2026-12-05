import { describe, expect, it, mock } from "bun:test";
import { mkdtempSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { UpdateStatus } from "@enzo/sdk";
import { GatewayError } from "@enzo/sdk";
import { act } from "react";
import { fileMemory, opening, type Restart, restartFile } from "./memory.ts";
import { CONVERSATION, enter, fakeClient, gone, screen, type, until } from "./testing.tsx";
import { RESTART_CODE, updateLine } from "./update.ts";

// The test screen runs version 0.1.0.
const OUT: UpdateStatus = {
  current: "0.1.0",
  latest: "0.3.0",
  available: true,
  can_update: true,
  how: null,
  notes: "https://github.com/Atishay8192261/Enzo/releases/tag/v0.3.0",
};
const LINE = "↑ Enzo 0.3.0 is out (you have 0.1.0) · click or /update to install";

describe("a newer Enzo in the terminal (ADR 0054)", () => {
  it("says so across the top; /update installs it, waits for it, then restarts the app", async () => {
    let running = "0.1.0";
    const applyUpdate = mock(async (version: string) => ({ version, restarting: true }));
    const health = mock(async () => ({ status: "ok" as const, version: running, env: "test" }));
    const onQuit = mock((_code?: number) => {});
    const client = fakeClient({ update: mock(async () => OUT), applyUpdate, health });
    await using s = await screen(client, { onQuit });
    await until(s, LINE);
    await enter(s, "/update");
    expect(applyUpdate).toHaveBeenCalledWith("0.3.0");
    await until(s, "Enzo 0.3.0 is installed. Restarting…");
    await new Promise((resolve) => setTimeout(resolve, 1500));
    expect(onQuit).not.toHaveBeenCalled(); // the gateway still runs the old version
    running = "0.3.0";
    for (let i = 0; i < 40 && onQuit.mock.calls.length === 0; i++)
      await new Promise((resolve) => setTimeout(resolve, 100));
    expect(onQuit.mock.calls).toEqual([[RESTART_CODE]]);
  });

  it("a click on the line runs /update", async () => {
    const applyUpdate = mock(async (version: string) => ({ version, restarting: false }));
    const client = fakeClient({ update: mock(async () => OUT), applyUpdate });
    await using s = await screen(client);
    const frame = await until(s, LINE);
    const row = frame.split("\n").findIndex((l) => l.includes("Enzo 0.3.0 is out"));
    await act(async () => {
      await s.mockMouse.click(10, row);
    });
    await until(s, "Nothing new was installed (still 0.3.0).");
    expect(applyUpdate).toHaveBeenCalledTimes(1);
  });

  it("/update later hides the line until the app starts again", async () => {
    const applyUpdate = mock(async (version: string) => ({ version, restarting: true }));
    const client = fakeClient({ update: mock(async () => OUT), applyUpdate });
    await using s = await screen(client);
    await until(s, LINE);
    await enter(s, "/update later");
    await until(s, "Hidden until Enzo starts again. /update installs Enzo 0.3.0.");
    await gone(s, "click or /update to install");
    expect(applyUpdate).not.toHaveBeenCalled();
  });

  it("where it can't install, /update says how and installs nothing", async () => {
    const how =
      "This is your always-on Enzo: on your computer, run `enzo update`, then `enzo deploy update`.";
    const applyUpdate = mock(async (version: string) => ({ version, restarting: true }));
    const found = { ...OUT, can_update: false, how };
    const client = fakeClient({ update: mock(async () => found), applyUpdate });
    await using s = await screen(client, { width: 120 });
    await until(s, "↑ Enzo 0.3.0 is out (you have 0.1.0) · /update says how");
    await enter(s, "/update");
    await until(s, "This is your always-on Enzo");
    expect(applyUpdate).not.toHaveBeenCalled();
  });

  it("a refused install says why, and the line stays", async () => {
    const applyUpdate = mock(async () => {
      throw new GatewayError(
        "/update failed: HTTP 409: Enzo is busy with something: update once it is done",
      );
    });
    const onQuit = mock((_code?: number) => {});
    const client = fakeClient({ update: mock(async () => OUT), applyUpdate });
    await using s = await screen(client, { onQuit, width: 120 });
    await until(s, LINE);
    await enter(s, "/update");
    const frame = await until(s, "Enzo is busy with something: update once it is done");
    expect(frame).toContain(LINE);
    expect(onQuit).not.toHaveBeenCalled();
  });

  it("when the gateway already runs a newer Enzo, /update only restarts the app", async () => {
    const applyUpdate = mock(async (version: string) => ({ version, restarting: true }));
    const onQuit = mock((_code?: number) => {});
    const updated = { ...OUT, current: "0.3.0", available: false };
    const client = fakeClient({ update: mock(async () => updated), applyUpdate });
    await using s = await screen(client, { onQuit });
    await until(s, "↑ Enzo 0.3.0 is installed · click or /update to restart onto it");
    await enter(s, "/update");
    expect(onQuit.mock.calls).toEqual([[RESTART_CODE]]);
    expect(applyUpdate).not.toHaveBeenCalled();
  });

  it("/update later puts off the restart too, and never quits", async () => {
    const onQuit = mock((_code?: number) => {});
    const updated = { ...OUT, current: "0.3.0", available: false };
    await using s = await screen(fakeClient({ update: mock(async () => updated) }), { onQuit });
    await until(s, "click or /update to restart onto it");
    await enter(s, "/update later");
    await until(s, "Hidden until Enzo starts again. /update restarts on Enzo 0.3.0.");
    await gone(s, "click or /update to restart onto it");
    expect(onQuit).not.toHaveBeenCalled();
  });

  it("a restart hands this window's chat and unsent words to the next app", async () => {
    const onQuit = mock((_code?: number) => {});
    const onRestart = mock((_r: Restart) => {});
    const updated = { ...OUT, current: "0.3.0", available: false };
    const client = fakeClient({ update: mock(async () => updated) });
    await using s = await screen(client, { onQuit, onRestart });
    await enter(s, "hello");
    await until(s, "hello");
    await type(s, "half a thought");
    const frame = await until(s, "click or /update to restart onto it");
    const row = frame.split("\n").findIndex((l) => l.includes("restart onto it"));
    await act(async () => {
      await s.mockMouse.click(10, row);
    });
    expect(onRestart.mock.calls).toEqual([[{ chat: CONVERSATION.id, draft: "half a thought" }]]);
    expect(onQuit.mock.calls).toEqual([[RESTART_CODE]]);
  });

  it("the words handed over are back in the input", async () => {
    // The placeholder never shows: the input is not empty.
    await using s = await screen(fakeClient(), {
      draft: "half a thought",
      ready: "half a thought",
    });
    await enter(s, " more");
    await until(s, "half a thought more"); // sent as one message
  });

  it("the newest release says so", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/update");
    await until(s, "Enzo 0.1.0 is the newest release.");
  });
});

describe("updateLine", () => {
  it("compares release numbers as numbers, and ignores a source build", () => {
    const at = (current: string) => ({ ...OUT, current, available: false });
    expect(updateLine(at("0.10.0"), "0.9.0", null)).toContain("Enzo 0.10.0 is installed");
    expect(updateLine(at("0.9.0"), "0.10.0", null)).toBeNull();
    expect(updateLine(at("0.9.0"), "0.9.0", null)).toBeNull();
    expect(updateLine(at("0.10.0"), "dev", null)).toBeNull();
    expect(updateLine(OUT, "0.1.0", "0.3.0")).toBeNull();
    expect(updateLine({ ...OUT, latest: "0.3.1" }, "0.1.0", "0.3.0")).toContain("0.3.1 is out");
    expect(updateLine(null, "0.1.0", null)).toBeNull();
    expect(updateLine(at("0.10.0"), "0.9.0", "0.10.0")).toBeNull(); // the restart put off
  });
});

describe("restartFile", () => {
  it("hands over once, privately, and only while fresh", () => {
    const dir = mkdtempSync(join(tmpdir(), "enzo-"));
    let now = 1_000_000;
    const file = restartFile({ ENZO_CONFIG_DIR: dir }, () => now);
    expect(file.take()).toBeNull();
    file.save({ chat: "c-7", draft: "half" });
    expect(statSync(join(dir, "restart.json")).mode & 0o777).toBe(0o600);
    expect(file.take()).toEqual({ chat: "c-7", draft: "half" });
    expect(file.take()).toBeNull(); // taken once
    file.save({ chat: null, draft: "" });
    expect(file.take()).toEqual({ chat: null, draft: "" });
    file.save({ chat: "c-7", draft: "old" });
    now += 11 * 60 * 1000; // a restart that failed long ago
    expect(file.take()).toBeNull();
    writeFileSync(join(dir, "restart.json"), "{not json");
    expect(file.take()).toBeNull();
  });
});

describe("opening", () => {
  const handing = (r: Restart | null) => ({ take: () => r });
  it("reopens the updating window's chat with its words, or a fresh one it had not sent", () => {
    const dir = mkdtempSync(join(tmpdir(), "enzo-"));
    const memory = fileMemory({ ENZO_CONFIG_DIR: dir });
    memory.set("other-window");
    expect(opening(true, memory, handing({ chat: "mine", draft: "hi" }))).toEqual({
      start: "last",
      draft: "hi",
    });
    expect(memory.get()).toBe("mine");
    expect(opening(true, memory, handing({ chat: null, draft: "x" }))).toEqual({
      start: "fresh",
      draft: "x",
    });
    expect(opening(true, memory, handing(null))).toEqual({ start: "last", draft: "" });
    const untouched = { take: mock(() => null) };
    expect(opening(false, memory, untouched)).toEqual({ start: "fresh", draft: "" });
    expect(untouched.take).not.toHaveBeenCalled(); // plain `enzo` leaves a handoff alone
  });
});
