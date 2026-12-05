import { describe, expect, it, mock } from "bun:test";
import type { UpdateStatus } from "@enzo/sdk";
import { GatewayError } from "@enzo/sdk";
import { act } from "react";
import { enter, fakeClient, gone, screen, until } from "./testing.tsx";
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
    const how = "This is your always-on Enzo: update it from your computer (`enzo deploy update`).";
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
  });
});
