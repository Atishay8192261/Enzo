import { afterEach, describe, expect, it, vi } from "vitest";
import {
  clearUnsent,
  draftChats,
  forgetAll,
  keepUnsent,
  loadDraft,
  peekUnsent,
  prune,
  received,
  saveDraft,
} from "./draftStore.ts";

afterEach(() => localStorage.clear());

const file = {
  path: "Documents/notes (2).txt",
  name: "notes (2).txt",
  location: "~/Enzo/Documents/notes (2).txt",
  bytes: 4,
  media_type: "text/plain",
};
const image = {
  id: "img_1",
  media_type: "image/png",
  width: 1,
  height: 1,
  bytes: 1,
  name: "red.png",
  stripped: [],
};

describe("drafts kept in the browser (case A7)", () => {
  it("keeps the words and what the gateway holds, with the name each file was dropped as", () => {
    saveDraft("c1", {
      text: "hi",
      chosen: [],
      images: [image],
      docs: [{ name: "notes.txt", file }],
    });
    expect(loadDraft("c1")).toEqual({
      text: "hi",
      chosen: [],
      images: [image],
      docs: [{ name: "notes.txt", file }],
    });
    expect(draftChats()).toEqual(["c1"]);
  });

  it("forgets an empty draft, keeps none for a chat with no id, and drops a damaged one", () => {
    saveDraft("c1", { text: "hi", chosen: [], images: [], docs: [] });
    saveDraft("c1", { text: "  ", chosen: [], images: [], docs: [] });
    expect(localStorage.getItem("enzo.draft.c1")).toBeNull();
    saveDraft("", { text: "hi", chosen: [], images: [], docs: [] });
    expect(localStorage.length).toBe(0);
    localStorage.setItem("enzo.draft.c2", "{not json");
    expect(loadDraft("c2")).toBeNull();
    expect(localStorage.getItem("enzo.draft.c2")).toBeNull();
    localStorage.setItem(
      "enzo.draft.c3",
      JSON.stringify({ text: "x", images: [{}, image], docs: [{ name: 1 }, { name: "a", file }] }),
    );
    expect(loadDraft("c3")).toEqual({
      text: "x",
      chosen: [],
      images: [image],
      docs: [{ name: "a", file }],
    });
  });

  it("prunes only the chats that are surely gone", async () => {
    for (const c of ["a", "b", "c"]) saveDraft(c, { text: c, chosen: [], images: [], docs: [] });
    await prune(async (chat) => {
      if (chat === "c") throw new Error("offline");
      return chat === "a";
    });
    expect(draftChats().sort()).toEqual(["a", "c"]);
  });

  it("works on in memory when the browser refuses storage", () => {
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(() => saveDraft("c1", { text: "hi", chosen: [], images: [], docs: [] })).not.toThrow();
    set.mockRestore();
  });

  it("keeps a sent message until Enzo has it, also for a chat with no id yet", () => {
    const m = (text: string) => ({ text, chosen: [], images: [], docs: [] });
    keepUnsent("c1", m("one"));
    keepUnsent("c1", m("two"));
    keepUnsent("", m("first words"));
    expect(peekUnsent("c1").map((x) => x.text)).toEqual(["one", "two"]);
    received("c1", ["two"]);
    expect(peekUnsent("c1").map((x) => x.text)).toEqual(["one"]);
    // The new chat got its id with that message: it is found under no id too.
    received("c9", ["first words"]);
    expect(peekUnsent("")).toEqual([]);
    clearUnsent("c1");
    expect(localStorage.getItem("enzo.unsent.c1")).toBeNull();
    keepUnsent("c2", m("x"));
    saveDraft("c3", m("y"));
    keepUnsent("", m("z"));
    forgetAll();
    expect(localStorage.length).toBe(0);
  });
});
