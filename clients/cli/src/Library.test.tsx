import { describe, expect, it, mock } from "bun:test";
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import type { Card, LibraryItem } from "@enzo/sdk";
import { freePath, openCopy, saveCopy } from "./library.ts";
import {
  arrow,
  done,
  enter,
  events,
  fakeClient,
  gone,
  paste,
  press,
  screen,
  sender,
  settle,
  type,
  until,
} from "./testing.tsx";

const ITEM: LibraryItem = {
  id: 7,
  path: "trip/budget.csv",
  title: "Trip budget",
  kind: "sheet",
  origin: "delivered",
  conversation_id: "c1",
  chat: "Lisbon",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  location: "~/Enzo/trip/budget.csv",
  bytes: 120,
  media_type: "text/csv",
};

describe("/library in the terminal (spec §10.2)", () => {
  it("ends a row that does not fit with …, never mid-word with no sign of more", async () => {
    const long = { ...ITEM, chat: "Plan my runs this week and the week after" };
    const library = mock(async () => ({ items: [long], folder: "~/Enzo", by_meaning: true }));
    await using s = await screen(fakeClient({ library }), { width: 100 });
    await enter(s, "/library");
    const frame = await until(s, "Your Library: pick one");
    const row = frame.split("\n").find((l) => l.includes("Trip budget")) ?? "";
    expect(row).toMatch(/Sheet · 120 bytes · Made in “Plan my runs…\s*│/);
  });

  it("lists what is kept; Enter offers open, save and remove; a copy is saved", async () => {
    const downloads = mkdtempSync(join(tmpdir(), "enzo-dl-"));
    const library = mock(async (q?: string) => ({
      items: q === "nothing" || q === "unseen" ? [] : [ITEM],
      folder: "~/Enzo",
      by_meaning: q !== "unseen",
    }));
    const file = mock(async () => new Blob(["Item,Cost\r\nHotel,300\r\n"]));
    await using s = await screen(fakeClient({ library, file }), { downloads });
    await enter(s, "/library nothing");
    await until(s, "Nothing in your Library matches “nothing”.");
    await enter(s, "/library unseen");
    await until(s, "searched by words only");
    await enter(s, "/library");
    let frame = await until(s, "Your Library: pick one");
    expect(frame).toContain("Trip budget");
    expect(frame).toContain("Sheet · 120 bytes · Made in “Lisbon”");
    await press(s, "RETURN");
    frame = await until(s, "What to do with it?");
    expect(frame).toContain("Save a copy");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Saved a copy of “Trip budget”:");
    expect(file).toHaveBeenCalledWith("trip/budget.csv");
    expect(readFileSync(join(downloads, "budget.csv"), "utf8")).toBe("Item,Cost\r\nHotel,300\r\n");
  });

  it("typing meant for the chat leaves the picker and lands in the input (#93)", async () => {
    const library = mock(async () => ({ items: [ITEM], folder: "~/Enzo", by_meaning: true }));
    const send = sender();
    await using s = await screen(fakeClient({ library, send }));
    await enter(s, "/library");
    await until(s, "Your Library: pick one");
    await type(s, "remind me at noon");
    await until(s, "Nothing matches.");
    await press(s, "RETURN");
    await gone(s, "Your Library: pick one");
    expect(await until(s, "remind me at noon")).not.toContain("Nothing matches.");
    await press(s, "RETURN"); // now it is the chat's: Enter sends it
    for (let i = 0; i < 100 && send.mock.calls.length === 0; i++) await settle(s, 20);
    expect(send.mock.calls[0]?.[1]).toBe("remind me at noon");

    await enter(s, "/library");
    await until(s, "Your Library: pick one");
    await type(s, "/");
    await gone(s, "Your Library: pick one");
    await type(s, "help");
    await until(s, "/help");
  });

  it("removes an item only after a yes", async () => {
    const removeFromLibrary = mock(async () => ITEM);
    const client = fakeClient({
      library: mock(async () => ({ items: [ITEM], folder: "~/Enzo", by_meaning: true })),
      removeFromLibrary,
    });
    await using s = await screen(client);
    await enter(s, "/libremove 7");
    const frame = await until(s, "Move it to the trash?");
    expect(frame).toContain("No, keep it");
    await press(s, "RETURN"); // the first choice keeps it
    await settle(s, 50);
    expect(removeFromLibrary).not.toHaveBeenCalled();
    await enter(s, "/libremove 7");
    await until(s, "Move it to the trash?");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "Moved “Trip budget” to the trash.");
    expect(removeFromLibrary).toHaveBeenCalledWith(7);
  });

  it("an empty Library says where files will land", async () => {
    await using s = await screen(fakeClient());
    await enter(s, "/library");
    await until(s, "Your Library is empty. Files Enzo makes for you land here (~/Enzo).");
  });

  it("a saved copy never overwrites a file already there", () => {
    const folder = mkdtempSync(join(tmpdir(), "enzo-dl-"));
    writeFileSync(join(folder, "budget.csv"), "mine");
    expect(freePath(folder, "budget.csv")).toBe(join(folder, "budget (2).csv"));
  });

  it("a saved copy never writes through a link, even one that leads nowhere", async () => {
    const folder = mkdtempSync(join(tmpdir(), "enzo-dl-"));
    const elsewhere = join(mkdtempSync(join(tmpdir(), "enzo-other-")), "victim.txt");
    symlinkSync(elsewhere, join(folder, "budget.csv"));
    const client = { file: async () => new Blob(["copy"]) };
    const saved = await saveCopy(client, ITEM, folder);
    expect(saved).toBe(join(folder, "budget (2).csv"));
    expect(readFileSync(saved, "utf8")).toBe("copy");
    expect(existsSync(elsewhere)).toBe(false);
  });

  it("opens each copy from a new folder only this user can enter (M21)", async () => {
    const client = { file: async () => new Blob(["copy"]) };
    const opened: string[] = [];
    const open = async (path: string) => {
      opened.push(path);
    };
    const first = await openCopy(client, ITEM, open);
    const second = await openCopy(client, ITEM, open);
    expect(opened).toEqual([first, second]);
    expect(dirname(first)).not.toBe(dirname(second));
    expect(dirname(first)).not.toBe(join(tmpdir(), "enzo-library", String(ITEM.id)));
    expect(basename(first)).toBe("budget.csv");
    expect(readFileSync(first, "utf8")).toBe("copy");
    if (process.platform !== "win32") expect(statSync(dirname(first)).mode & 0o777).toBe(0o700);
  });
});

const KETTLES: Card = {
  kind: "products",
  title: "Kettles under £40",
  items: [
    {
      title: "Steel kettle",
      price: "£29.99",
      note: "Best value",
      source: "https://www.argos.co.uk/p/1",
      site: "argos.co.uk/p/1",
    },
  ],
};

describe("cards and citations in the terminal (spec §10.3)", () => {
  it("draws a card as a clean block under the reply, its source on its own line", async () => {
    const send = sender(() => events(done({ text: "One good kettle.", cards: [KETTLES] })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "kettles?");
    const frame = await until(s, "Products: Kettles under £40");
    const rows = frame.split("\n");
    const at = rows.findIndex((r) => r.includes("Products: Kettles under £40"));
    expect(rows.findIndex((r) => r.includes("One good kettle."))).toBeLessThan(at);
    expect(rows[at + 1]).toContain("1. Steel kettle · £29.99 · Best value");
    expect(rows[at + 2]?.trim().replace(/^│\s*/, "")).toBe("argos.co.uk/p/1");
  });

  it("names the prices nothing Enzo read under the reply (ADR 0079)", async () => {
    const send = sender(() =>
      events(done({ text: "A copper kettle is about £59.", unchecked: ["£59"] })),
    );
    await using s = await screen(fakeClient({ send }));
    await enter(s, "kettles?");
    await until(s, "! Not checked live: £59. Ask Enzo to check before you rely on it.");
  });

  it("names where unkept results came from right under the reply (ADR 0080)", async () => {
    const source = {
      service: "Google Maps",
      title: "Blue Bottle",
      url: "https://maps.google.com/?cid=1",
    };
    const send = sender(() => events(done({ text: "Blue Bottle opens at 7.", sources: [source] })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "coffee?");
    const frame = await until(s, "Sources: Google Maps");
    const rows = frame.split("\n");
    const at = rows.findIndex((r) => r.includes("Sources: Google Maps"));
    expect(rows[at - 1]).toContain("Blue Bottle opens at 7.");
    expect(rows[at + 1]).toContain("Blue Bottle");
    expect(rows[at + 2]).toContain("https://maps.google.com/?cid=1");
  });

  it("says what Enzo used under the reply, and lists it with details on (ADR 0084)", async () => {
    const used = { memories: ["Likes oolong tea", null], chats: ["Trip to Lisbon"] };
    const send = sender(() => events(done({ text: "Oolong it is.", used })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "tea?");
    const frame = await until(s, "Used 2 memories, 1 past chat");
    const rows = frame.split("\n");
    const at = rows.findIndex((r) => r.includes("Used 2 memories, 1 past chat"));
    expect(rows[at - 1]).toContain("Oolong it is.");
    expect(rows[at + 1]).toContain("Likes oolong tea");
    expect(rows[at + 2]).toContain("a memory you have since forgotten or changed");
    expect(rows[at + 3]).toContain("Trip to Lisbon");
    expect(frame).not.toContain("/forget <number>"); // an older Enzo sends no numbers
  });

  it("numbers each memory it used, so one can be forgotten by its number", async () => {
    const used = {
      memories: ["Likes oolong tea", null],
      memory_numbers: [7, null],
      chats: ["Trip to Lisbon"],
    };
    const send = sender(() => events(done({ text: "Oolong it is.", used })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "tea?");
    const frame = await until(s, "Used 2 memories, 1 past chat");
    const rows = frame.split("\n");
    const at = rows.findIndex((r) => r.includes("Used 2 memories, 1 past chat"));
    expect(rows[at + 1]).toContain("#7 Likes oolong tea");
    expect(rows[at + 2]).toContain("a memory you have since forgotten or changed");
    expect(rows[at + 2]).not.toContain("#");
    expect(rows[at + 3]).toContain("Trip to Lisbon");
    expect(rows[at + 4]).toContain("Forget one with /forget <number>, or tell Enzo what changed.");
  });

  it("says nothing about it when nothing was recalled", async () => {
    const send = sender(() => events(done({ text: "Lima.", used: null })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "capital of Peru?");
    const frame = await until(s, "Lima.");
    expect(frame).not.toContain("Used ");
  });

  it("keeps punctuation before a citation", async () => {
    const text = "Kettles start at £30 [argos.co.uk/k](https://www.argos.co.uk/k).";
    const send = sender(() => events(done({ text })));
    await using s = await screen(fakeClient({ send }));
    await enter(s, "kettles?");
    const frame = await until(s, "Kettles start at £30.");
    expect(frame).not.toContain("argos.co.uk/k).");
  });
});

describe("documents dragged onto the terminal (ADR 0042)", () => {
  it("are saved in the Enzo folder and named in the message", async () => {
    const dir = mkdtempSync(join(tmpdir(), "enzo-doc-"));
    const lease = join(dir, "My lease.pdf");
    writeFileSync(lease, "%PDF");
    const send = sender();
    const client = fakeClient({ send });
    await using s = await screen(client);
    await paste(s, lease.replaceAll(" ", "\\ "));
    await until(s, "Attached: Documents/My lease.pdf");
    const [, options] = (client.uploadDocument as ReturnType<typeof mock>).mock.calls[0] ?? [];
    expect(options).toMatchObject({ name: "My lease.pdf", temporary: false });
    await type(s, "what is the rent?");
    await press(s, "RETURN");
    await settle(s, 100);
    expect(send.mock.calls[0]?.[1]).toBe("Attached: Documents/My lease.pdf what is the rent?");
  });
  it("a recording is saved too, to be turned into text on a card (ADR 0078)", async () => {
    const dir = mkdtempSync(join(tmpdir(), "enzo-rec-"));
    const call = join(dir, "standup.m4a");
    writeFileSync(call, "....ftypM4A ");
    const client = fakeClient({ send: sender() });
    await using s = await screen(client);
    await paste(s, call);
    await until(s, "Attached: Documents/standup.m4a");
    const [data, options] = (client.uploadDocument as ReturnType<typeof mock>).mock.calls[0] ?? [];
    expect(options).toMatchObject({ name: "standup.m4a" });
    // Streamed from the file, never read whole first: a long recording can be gigabytes, and
    // Bun reads a whole Bun.file body at once before an HTTPS request.
    expect(data).toBeInstanceOf(ReadableStream);
  });
});
