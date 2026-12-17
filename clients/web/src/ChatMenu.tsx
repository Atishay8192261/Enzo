import { type ReactNode, useEffect, useRef, useState } from "react";
import { Icon } from "./Shell.tsx";

/**
 * The round `•••` button at the top right of the chat column. It opens a small glass menu with
 * what used to crowd the header: the model, how full the chat is, Back, Fork and Export. Escape,
 * a click outside or a pick closes it, and the focus goes back to the button.
 */
export function ChatMenu({ children }: { children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => setOpen(false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <div className="chat-more">
      <button
        ref={button}
        type="button"
        className="round"
        aria-label="More"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((on) => !on)}
      >
        <Icon name="more" />
      </button>
      {open && (
        <>
          <button
            type="button"
            className="menu-scrim"
            aria-label="Close the menu"
            tabIndex={-1}
            onClick={close}
          />
          <fieldset className="menu" aria-label="Chat menu">
            {children(close)}
          </fieldset>
        </>
      )}
    </div>
  );
}
