import { decodePasteBytes } from "@opentui/core";
import { useKeyboard, usePaste } from "@opentui/react";
import { useRef, useState } from "react";

/** What the user typed on a one-time sign-in card. */
export interface TypedLogin {
  username: string;
  password: string;
}

/** The site a card is for, as people read it: "example.com", not "https://example.com". */
export function siteName(site: string | null): string {
  if (!site) return "this site";
  try {
    return new URL(site).host.replace(/^www\./, "");
  } catch {
    return site;
  }
}

/**
 * The username and password for a one-time sign-in card (ADR 0093): the username shows as typed
 * (it starts as the card's hint), the password as dots only. The password lives in a ref, never
 * in React state, and is handed over once on Enter; nothing typed here goes into the chat.
 */
export function SignInPrompt({
  site,
  usernameHint,
  onSubmit,
  onCancel,
}: {
  site: string | null;
  usernameHint: string | null;
  onSubmit: (typed: TypedLogin) => void;
  onCancel: () => void;
}) {
  const [step, setStep] = useState<"username" | "password">("username");
  const [username, setUsername] = useState(usernameHint ?? "");
  const password = useRef("");
  const [length, setLength] = useState(0);
  const setPassword = (next: string) => {
    password.current = next;
    setLength(next.length);
  };
  const edit = (change: (text: string) => string) =>
    step === "username" ? setUsername(change) : setPassword(change(password.current));

  useKeyboard((e) => {
    if (e.name === "escape" || (e.ctrl && e.name === "c")) {
      setPassword("");
      return onCancel();
    }
    if (e.name === "return" || e.name === "enter" || e.name === "linefeed") {
      if (step === "username") return setStep("password");
      const typed = { username: username.trim(), password: password.current };
      setPassword("");
      if (typed.password) onSubmit(typed);
      return;
    }
    // Tab moves between the two lines, as in a form.
    if (e.name === "tab") return setStep(step === "password" ? "username" : "password");
    if (e.name === "backspace") return edit((text) => text.slice(0, -1));
    if (e.ctrl && e.name === "u") return edit(() => "");
    if (!e.ctrl && !e.meta && e.sequence.length === 1 && e.sequence >= " ") {
      edit((text) => text + e.sequence);
    }
  });
  usePaste((e) => {
    const pasted = decodePasteBytes(e.bytes).replace(/\r?\n$/, "");
    edit((text) => text + pasted);
  });

  const name = siteName(site);
  const dots = length ? `${"•".repeat(Math.min(length, 40))} ${length} characters` : "";
  return (
    <box
      border
      borderColor="cyan"
      title={` Sign in to ${name} · used once, never saved · Esc cancels `}
      flexDirection="column"
      flexShrink={0}
    >
      <text>
        {step === "username" ? "› " : "  "}Username or email: {username}
      </text>
      <text>
        {step === "password" ? "› " : "  "}Password (hidden): {dots}
      </text>
      <text fg="gray">
        {step === "username"
          ? "Enter goes to the password"
          : "Enter signs in · Tab goes back to the username"}
      </text>
    </box>
  );
}
