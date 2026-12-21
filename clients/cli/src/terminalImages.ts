/**
 * Images shown in the transcript (R2-07, ADR 0092). The renderer draws them (an `<image>` node
 * in its own cell grid), so a scroll or a resize never leaves stray escape codes on screen. What
 * is decided here is only whether to ask it to, and how big.
 */
import { createContext } from "react";
import { MAX_IMAGE_BYTES } from "./images.ts";

/** What the terminal can show: the Kitty graphics protocol, sixel, or nothing (text only). */
export type ImageProtocol = "off" | "kitty" | "sixel";

type Env = Record<string, string | undefined>;

/**
 * From the environment only; the terminal is never asked. `ENZO_IMAGES=off|kitty|sixel|iterm`
 * wins ("iterm" is sixel, the way iTerm2 shows images through the renderer). Without it: Kitty,
 * Ghostty and WezTerm speak the Kitty protocol, iTerm2 speaks sixel, and everything else, or
 * tmux and screen (which swallow the sequences), shows text.
 */
export function imageProtocol(env: Env): ImageProtocol {
  switch (env.ENZO_IMAGES?.toLowerCase()) {
    case "off":
      return "off";
    case "kitty":
      return "kitty";
    case "sixel":
    case "iterm":
      return "sixel";
  }
  if (env.TMUX || env.STY) return "off";
  if (env.KITTY_WINDOW_ID || env.TERM === "xterm-kitty") return "kitty";
  if (env.TERM_PROGRAM === "ghostty" || env.TERM_PROGRAM === "WezTerm") return "kitty";
  if (env.TERM_PROGRAM === "iTerm.app" || env.LC_TERMINAL === "iTerm2") return "sixel";
  return "off";
}

/** Rows for an image `columns` wide, keeping its shape (a cell is about twice as tall as wide). */
export function imageRows(columns: number, width: number, height: number, cap: number): number {
  const rows = Math.round((columns * height) / (width * 2));
  return Math.max(1, Math.min(cap, rows));
}

/** Whether a file is small enough to show (the same limit as an attached image). */
export function imageSized(bytes: number): boolean {
  return bytes <= MAX_IMAGE_BYTES;
}

/** What stands in for an image that is not drawn: its file when known. */
export function placeholder(where: string | undefined): string {
  return where ? `[image: ${where}]` : "[image]";
}

/** Where an image this app attached came from: its file (shown by name when drawing is off), or
 * its bytes (pasted from the clipboard). Kept in memory for this run only. */
export interface KnownImage {
  path?: string;
  bytes?: Uint8Array;
}

/** What the transcript needs to show images: the protocol, what was attached here, a way to
 * fetch a file Enzo made, and a way to fetch an image kept earlier (an old chat's). */
export interface ImageSupport {
  protocol: ImageProtocol;
  known: Map<string, KnownImage>;
  load(path: string): Promise<Uint8Array>;
  kept(id: string): Promise<Uint8Array>;
}

export const ImagesContext = createContext<ImageSupport>({
  protocol: "off",
  known: new Map(),
  load: () => Promise.reject(new Error("images are off")),
  kept: () => Promise.reject(new Error("images are off")),
});

/** The kinds of file the renderer can decode. */
export function drawable(mediaType: string): boolean {
  return ["image/png", "image/jpeg", "image/gif", "image/webp"].includes(mediaType);
}
