import { describe, expect, it } from "vitest";
import { FORGOTTEN_MEMORY, UNTITLED_CHAT, usedLines, usedWords } from "./used.ts";

describe("what Enzo used, in words (ADR 0084)", () => {
  it("counts memories and past chats, singular and plural", () => {
    expect(usedWords({ memories: ["a", "b", "c"], chats: ["x"] })).toBe(
      "Used 3 memories, 1 past chat",
    );
    expect(usedWords({ memories: ["a"], chats: ["x", "y"] })).toBe("Used 1 memory, 2 past chats");
    expect(usedWords({ memories: ["a"], chats: [] })).toBe("Used 1 memory");
    expect(usedWords({ memories: [], chats: ["x"] })).toBe("Used 1 past chat");
  });

  it("says nothing when nothing was used", () => {
    expect(usedWords({ memories: [], chats: [] })).toBeNull();
    expect(usedWords(undefined)).toBeNull();
  });

  it("lists each memory's words, then each chat's title; forgotten ones never show old words", () => {
    expect(usedLines({ memories: ["Likes oolong", null], chats: ["Trip", null] })).toEqual([
      "Likes oolong",
      FORGOTTEN_MEMORY,
      "Trip",
      UNTITLED_CHAT,
    ]);
    expect(FORGOTTEN_MEMORY).toBe("a memory you have since forgotten or changed");
  });
});
