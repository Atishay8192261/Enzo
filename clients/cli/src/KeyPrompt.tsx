import { decodePasteBytes } from "@opentui/core";
import { useKeyboard, usePaste } from "@opentui/react";
import { useRef, useState } from "react";

/**
 * Reads a secret without ever drawing it: typed or pasted characters show as dots only.
 * The key lives in a ref, not React state, and is handed over once on Enter.
 */
export function KeyPrompt({
  provider,
  what,
  exact,
  onSubmit,
  onCancel,
}: {
  provider: string;
  /** What is pasted, e.g. "Google OAuth client file"; an API key by default. */
  what?: string;
  /** Keep spaces as typed, ends included (a passphrase or password), where a key is trimmed. */
  exact?: boolean;
  onSubmit: (key: string) => void;
  onCancel: () => void;
}) {
  const key = useRef("");
  const [length, setLength] = useState(0);
  const update = (next: string) => {
    key.current = next;
    setLength(next.length);
  };

  useKeyboard((e) => {
    if (e.name === "escape" || (e.ctrl && e.name === "c")) {
      // Used here: Ctrl+C closes the box and never also quits the app behind it (#418).
      e.preventDefault();
      return onCancel();
    }
    if (e.name === "return" || e.name === "enter" || e.name === "linefeed") {
      const value = exact ? key.current : key.current.trim();
      update("");
      if (value) onSubmit(value);
      return;
    }
    if (e.name === "backspace") return update(key.current.slice(0, -1));
    if (e.ctrl && e.name === "u") return update("");
    if (!e.ctrl && !e.meta && e.sequence.length === 1 && e.sequence >= " ") {
      update(key.current + e.sequence);
    }
  });
  usePaste((e) => {
    const pasted = decodePasteBytes(e.bytes);
    update(key.current + (exact ? pasted.replace(/\r?\n$/, "") : pasted.replace(/\s+/g, "")));
  });

  return (
    <box
      border
      borderColor="cyan"
      title={`Paste your ${what ?? `${provider} API key`} (hidden) · Enter saves · Esc cancels`}
      height={3}
    >
      <text>
        {length
          ? `${"•".repeat(Math.min(length, 40))} ${length} character${length === 1 ? "" : "s"}`
          : " "}
      </text>
    </box>
  );
}
