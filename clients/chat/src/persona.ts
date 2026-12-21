/** Enzo's persona (ADR 0081): the name the user gave it, and the face that shows what it is doing. */

import type { GatewayClient } from "@enzo/sdk";
import type { ChatState } from "./chat.ts";

export type PersonaClient = Pick<
  GatewayClient,
  "persona" | "choosePersona" | "savePersonaWords" | "openPersona"
>;

/** What the face shows. Character is in Enzo's words; state is in its face. */
export type Mood = "away" | "waiting" | "acting" | "thinking" | "idle";

export const DEFAULT_NAME = "Enzo";

/**
 * The face's mood from the chat state both clients keep; the first that applies wins. A waiting
 * card beats a running step: the user is the one who has to act.
 */
export function mood(state: Pick<ChatState, "online" | "status" | "approvals" | "working">): Mood {
  if (!state.online || state.status === "offline") return "away";
  if (state.approvals.length > 0) return "waiting";
  if (state.working > 0) return "acting";
  if (state.status === "streaming") return "thinking";
  return "idle";
}

/** The terminal's face: five cells each, every character one cell wide. */
export const FACE: Record<Mood, string> = {
  idle: "(•‿•)",
  thinking: "(·_·)",
  acting: "(•ᴗ•)",
  waiting: "(°o°)",
  away: "(-_-)",
};

/** What each mood says Enzo is doing, after its name. */
export const DOING: Record<Mood, string> = {
  idle: "is here",
  thinking: "is thinking",
  acting: "is working on it",
  waiting: "is waiting for you",
  away: "can't be reached",
};

/** The face's words, for its label and the terminal header: "Jarvis is waiting for you". */
export function moodWords(name: string, m: Mood): string {
  return `${name || DEFAULT_NAME} ${DOING[m]}`;
}
