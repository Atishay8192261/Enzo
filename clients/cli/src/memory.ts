import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ConversationMemory } from "@enzo/chat";

/** ~/.config/enzo (or ENZO_CONFIG_DIR / XDG_CONFIG_HOME). */
function configDir(env: NodeJS.ProcessEnv): string {
  return env.ENZO_CONFIG_DIR ?? join(env.XDG_CONFIG_HOME ?? join(homedir(), ".config"), "enzo");
}

/** The terminal remembers its conversation in the settings folder. */
export function fileMemory(env: NodeJS.ProcessEnv = process.env): ConversationMemory {
  const dir = configDir(env);
  const file = join(dir, "conversation");
  return {
    get() {
      try {
        return readFileSync(file, "utf8").trim() || null;
      } catch {
        return null; // first run
      }
    },
    set(id) {
      mkdirSync(dir, { recursive: true });
      writeFileSync(file, `${id}\n`, { mode: 0o600 });
    },
  };
}

/** What a terminal app restarting after an update hands to the next one (ADR 0054): its own
 * chat (null: a fresh one, not yet sent) and what was typed but not sent. */
export interface Restart {
  chat: string | null;
  draft: string;
}

/** A handoff older than this is from some other time (the restart failed): ignored. */
const RESTART_FRESH_MS = 10 * 60 * 1000;

export function restartFile(env: NodeJS.ProcessEnv = process.env, now = () => Date.now()) {
  const dir = configDir(env);
  const file = join(dir, "restart.json");
  return {
    save(r: Restart) {
      mkdirSync(dir, { recursive: true });
      writeFileSync(file, JSON.stringify({ ...r, at: now() }), { mode: 0o600 });
    },
    /** The handoff, once: it is removed as it is read. */
    take(): Restart | null {
      let raw: string;
      try {
        raw = readFileSync(file, "utf8");
      } catch {
        return null;
      }
      rmSync(file, { force: true });
      try {
        const r = JSON.parse(raw) as Partial<Restart> & { at?: unknown };
        if (typeof r.at !== "number" || now() - r.at > RESTART_FRESH_MS) return null;
        const chat = typeof r.chat === "string" ? r.chat : null;
        return { chat, draft: typeof r.draft === "string" ? r.draft : "" };
      } catch {
        return null;
      }
    },
  };
}

/** How the app opens: `enzo` fresh, `enzo -c` in the last chat; after an update from the app
 * (ADR 0054) in the chat that window had (fresh if it had sent nothing), with its unsent words. */
export function opening(
  resume: boolean,
  memory: ConversationMemory,
  restarts: { take(): Restart | null },
): { start: "last" | "fresh"; draft: string } {
  const handoff = resume ? restarts.take() : null;
  if (handoff === null) return { start: resume ? "last" : "fresh", draft: "" };
  if (handoff.chat !== null) memory.set(handoff.chat);
  return { start: handoff.chat !== null ? "last" : "fresh", draft: handoff.draft };
}
