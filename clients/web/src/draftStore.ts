import type { FileReference } from "@enzo/chat";
import type { DeliveredFile, UploadedImage } from "@enzo/sdk";

/**
 * What the user was writing in a chat and hasn't sent, kept in this browser so a reload or a
 * closed tab doesn't lose it (case A7). Only what the gateway already holds is kept: the words,
 * the "@" file picks, and pictures and documents once they finished uploading (each is stored by
 * the gateway at once, so only its record is kept here, never the file).
 *
 * The draft is cleared the moment Send hands the message on: from then on it is the send path's
 * (and the waiting queue's) to keep. A temporary chat's draft is never kept, so it can't outlive
 * the chat; a chat deleted forever loses its draft the next time the app starts (see `prune`).
 */
export interface SavedDraft {
  text: string;
  chosen: FileReference[];
  images: UploadedImage[];
  /** Each with the name it was dropped as (the gateway may save it as "notes (2).txt"). */
  docs: { name: string; file: DeliveredFile }[];
}

const PREFIX = "enzo.draft.";

function storage(): Storage | undefined {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined; // storage refused (private mode): drafts live in memory only
  }
}

const empty = (d: SavedDraft) =>
  d.text.trim() === "" && d.images.length === 0 && d.docs.length === 0;

/** Keep a chat's draft, or forget it when it is empty or null. */
export function saveDraft(chat: string, draft: SavedDraft | null): void {
  if (!chat) return;
  try {
    const s = storage();
    if (!draft || empty(draft)) s?.removeItem(PREFIX + chat);
    else s?.setItem(PREFIX + chat, JSON.stringify(draft));
  } catch {
    // full or refused: the draft stays in memory for this tab
  }
}

/** A chat's kept draft, or null. A damaged entry is dropped, never shown half. */
export function loadDraft(chat: string): SavedDraft | null {
  if (!chat) return null;
  const s = storage();
  try {
    const raw = s?.getItem(PREFIX + chat);
    if (!raw) return null;
    const d = JSON.parse(raw) as Partial<SavedDraft>;
    if (typeof d.text !== "string" || !Array.isArray(d.images) || !Array.isArray(d.docs))
      throw new Error("damaged");
    return {
      text: d.text,
      chosen: Array.isArray(d.chosen) ? d.chosen : [],
      images: d.images.filter((i) => typeof i?.id === "string"),
      docs: d.docs.filter((x) => typeof x?.name === "string" && typeof x.file?.path === "string"),
    };
  } catch {
    s?.removeItem(PREFIX + chat);
    return null;
  }
}

/** The chats that have a kept draft. */
export function draftChats(): string[] {
  const s = storage();
  if (!s) return [];
  const found: string[] = [];
  for (let i = 0; i < s.length; i++) {
    const key = s.key(i);
    if (key?.startsWith(PREFIX)) found.push(key.slice(PREFIX.length));
  }
  return found;
}

/**
 * Forget the drafts of chats that are gone for good (deleted forever, or a temporary chat that
 * expired). `exists` answers false only when the gateway says the chat is not there; any other
 * failure (offline) keeps the draft.
 */
export async function prune(exists: (chat: string) => Promise<boolean>): Promise<void> {
  for (const chat of draftChats()) {
    try {
      if (!(await exists(chat))) saveDraft(chat, null);
    } catch {
      // can't tell now: keep it
    }
  }
}
