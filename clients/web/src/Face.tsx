import { type Mood, moodWords } from "@enzo/chat";
import type { ReactNode } from "react";

/** Eyes and mouth per mood: one face for every preset (ADR 0081 #7). */
const FEATURES: Record<Mood, ReactNode> = {
  idle: (
    <>
      <circle className="eye" cx="11" cy="13" r="2" />
      <circle className="eye" cx="21" cy="13" r="2" />
      <path d="M10.5 19 Q16 24 21.5 19" />
    </>
  ),
  thinking: (
    <>
      <circle className="eye" cx="10" cy="11" r="2" />
      <circle className="eye" cx="20" cy="11" r="2" />
      <path d="M12 21 H20" />
    </>
  ),
  acting: (
    <>
      <ellipse className="eye" cx="11" cy="13.5" rx="2.2" ry="1.3" />
      <ellipse className="eye" cx="21" cy="13.5" rx="2.2" ry="1.3" />
      <path d="M11 20 Q16 23.5 21 20" />
    </>
  ),
  waiting: (
    <>
      <circle className="eye" cx="11" cy="12.5" r="2.8" />
      <circle className="eye" cx="21" cy="12.5" r="2.8" />
      <circle className="mouth-o" cx="16" cy="21.5" r="2.2" />
    </>
  ),
  away: (
    <>
      <path d="M8.5 13.5 H13.5" />
      <path d="M18.5 13.5 H23.5" />
      <path d="M12 21 H20" />
    </>
  ),
};

/**
 * Enzo's face (ADR 0081, #87): what it is doing at a glance. Its label says the same in words,
 * with the name the user gave it ("Jarvis is waiting for you").
 */
export function Face({ mood, name }: { mood: Mood; name: string }) {
  const words = moodWords(name, mood);
  return (
    <span className={`face ${mood}`} role="img" aria-label={words} title={words}>
      <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false">
        <circle className="head" cx="16" cy="16" r="14.5" />
        {FEATURES[mood]}
      </svg>
    </span>
  );
}
