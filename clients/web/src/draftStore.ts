import type { FileReference } from "@enzo/chat";
import type { DeliveredFile, UploadedImage } from "@enzo/sdk";

/**
 * What the user was writing in a chat and hasn't sent, kept in this browser so a reload or a
 * closed tab doesn't lose it (case A7). Only what the gateway already holds is kept: the words,
 * the "@" file picks, and pictures and documents once they finished uploading (each is stored by
 * the gateway at once, so only its record is kept here, never the file).
 *
 * Two kinds are kept per chat. The draft is what is in the box now. An unsent message is one
 * Send handed on that Enzo has not yet answered it has (it may be down or restarting): it stays
 * until Enzo's reply starts, and goes back into the box on the next open if it never does.
 *
 * A temporary chat keeps neither, so nothing outlives it. Delete forever, Empty trash and signing
 * out forget them, and so does a start that finds the chat gone for good (see `prune`).
 */
export interface SavedDraft {
  text: string;
  chosen: FileReference[];
  images: UploadedImage[];
  /** Each with the name it was dropped as (the gateway may save it as "notes (2).txt"). */
  docs: { name: string; file: DeliveredFile }[];
}

const DRAFT = "enzo.draft.";
const UNSENT = "enzo.unsent.";
/** The key of a new chat that has no id yet (its first message makes it). */
const NEW = "_new";

function storage(): Storage | undefined {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined; // storage refused (private mode): drafts live in memory only
  }
}

const empty = (d: SavedDraft) =>
  d.text.trim() === "" && d.images.length === 0 && d.docs.length === 0;

function write(key: string, value: unknown): void {
  try {
    const s = storage();
    if (value === null) s?.removeItem(key);
    else s?.setItem(key, JSON.stringify(value));
  } catch {
    // full or refused: it stays in memory for this tab
  }
}

/** One kept draft, checked: a damaged one is null, never shown half. */
function parse(d: unknown): SavedDraft | null {
  const o = d as Partial<SavedDraft> | null;
  if (!o || typeof o.text !== "string" || !Array.isArray(o.images) || !Array.isArray(o.docs))
    return null;
  return {
    text: o.text,
    chosen: Array.isArray(o.chosen) ? o.chosen : [],
    images: o.images.filter((i) => typeof i?.id === "string"),
    docs: o.docs.filter((x) => typeof x?.name === "string" && typeof x.file?.path === "string"),
  };
}

function read(key: string): unknown {
  const s = storage();
  try {
    const raw = s?.getItem(key);
    return raw ? (JSON.parse(raw) as unknown) : null;
  } catch {
    s?.removeItem(key);
    return null;
  }
}

/** Keep a chat's draft, or forget it when it is empty or null. */
export function saveDraft(chat: string, draft: SavedDraft | null): void {
  if (!chat) return;
  write(DRAFT + chat, !draft || empty(draft) ? null : draft);
}

/** A chat's kept draft, or null. A damaged entry is dropped. */
export function loadDraft(chat: string): SavedDraft | null {
  if (!chat) return null;
  const raw = read(DRAFT + chat);
  const d = raw === null ? null : parse(raw);
  if (raw !== null && d === null) write(DRAFT + chat, null);
  return d;
}

/** Keep a message Send handed on until Enzo has it (see `received`). */
export function keepUnsent(chat: string, message: SavedDraft): void {
  if (empty(message)) return;
  const key = UNSENT + (chat || NEW);
  write(key, [...takeAll(key, false), message]);
}

/**
 * Enzo has these messages (its reply started): forget them. A message sent from a new chat was
 * kept before the chat had an id, so it is looked for there too.
 */
export function received(chat: string, texts: readonly string[]): void {
  for (const key of chat ? [UNSENT + chat, UNSENT + NEW] : [UNSENT + NEW]) {
    const left = takeAll(key, false);
    for (const text of texts) {
      const at = left.findIndex((m) => m.text === text);
      if (at >= 0) left.splice(at, 1);
    }
    write(key, left.length ? left : null);
  }
}

/** The messages of a chat Enzo never took: they go back into the box (then `clearUnsent`). */
export function peekUnsent(chat: string): SavedDraft[] {
  return takeAll(UNSENT + (chat || NEW), false);
}

/** Forget a chat's unsent messages: they are back in its box, kept as its draft. */
export function clearUnsent(chat: string): void {
  write(UNSENT + (chat || NEW), null);
}

function takeAll(key: string, remove: boolean): SavedDraft[] {
  const raw = read(key);
  if (remove || (raw !== null && !Array.isArray(raw))) write(key, null);
  return Array.isArray(raw) ? raw.flatMap((d) => parse(d) ?? []) : [];
}

/** The chats that have a kept draft or unsent message. */
export function draftChats(): string[] {
  const s = storage();
  if (!s) return [];
  const found = new Set<string>();
  for (let i = 0; i < s.length; i++) {
    const key = s.key(i);
    for (const prefix of [DRAFT, UNSENT])
      if (key?.startsWith(prefix) && key !== UNSENT + NEW) found.add(key.slice(prefix.length));
  }
  return [...found];
}

/** Forget everything kept for a chat (it was deleted forever). */
export function forgetChat(chat: string): void {
  write(DRAFT + chat, null);
  write(UNSENT + chat, null);
}

/** Forget every chat's draft and unsent message: this browser is signed out. */
export function forgetAll(): void {
  for (const chat of draftChats()) forgetChat(chat);
  write(UNSENT + NEW, null);
}

/**
 * Forget the drafts of chats that are gone for good (deleted forever, or a temporary chat that
 * expired). `exists` answers false only when the gateway says the chat is not there; any other
 * failure (offline) keeps the draft.
 */
export async function prune(exists: (chat: string) => Promise<boolean>): Promise<void> {
  for (const chat of draftChats()) {
    try {
      if (!(await exists(chat))) forgetChat(chat);
    } catch {
      // can't tell now: keep it
    }
  }
}
