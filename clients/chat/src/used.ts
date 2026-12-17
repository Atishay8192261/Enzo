import type { Used } from "@enzo/sdk";

/** What a memory forgotten or corrected since reads as: never its old words (ADR 0084). */
export const FORGOTTEN_MEMORY = "a memory you have since forgotten or changed";
export const UNTITLED_CHAT = "an untitled chat";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The line under a reply: "Used 3 memories, 1 past chat"; null when nothing was used. */
export function usedWords(used: Used | undefined): string | null {
  const parts = [
    used?.memories.length ? plural(used.memories.length, "memory", "memories") : null,
    used?.chats.length ? plural(used.chats.length, "past chat", "past chats") : null,
  ].filter((p) => p !== null);
  return parts.length > 0 ? `Used ${parts.join(", ")}` : null;
}

/** What opening that line lists: each memory's words, then each past chat's title. */
export function usedLines(used: Used): string[] {
  return [
    ...used.memories.map((m) => m ?? FORGOTTEN_MEMORY),
    ...used.chats.map((c) => c ?? UNTITLED_CHAT),
  ];
}
