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

/** Under a numbered list: how to act on one of them, where commands are typed. */
export const USED_HINT = "Forget one with /forget <number>, or tell Enzo what changed.";

/**
 * What opening that line lists: each memory's words, then each past chat's title. `numbered`
 * puts a standing memory's number first ("#7 Likes oolong"), for an app with `/forget`.
 */
export function usedLines(used: Used, numbered = false): string[] {
  const numbers = used.memory_numbers ?? [];
  return [
    ...used.memories.map((m, i) => {
      const n = numbered && m !== null ? numbers[i] : null;
      return n ? `#${n} ${m}` : (m ?? FORGOTTEN_MEMORY);
    }),
    ...used.chats.map((c) => c ?? UNTITLED_CHAT),
  ];
}

/** Whether a numbered list would show any number to act on. */
export function usedNumbered(used: Used): boolean {
  return used.memories.some((m, i) => m !== null && Boolean(used.memory_numbers?.[i]));
}
