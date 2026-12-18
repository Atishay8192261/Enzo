import type { GatewayClient } from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Shell.tsx";
import { useDismiss } from "./Thread.tsx";

/** The preview is asked for this often while a browser step runs (ADR 0099). */
export const LENS_MS = 2000;
const ALT = "What the browser shows now";

export type LensClient = Partial<Pick<GatewayClient, "browserPreview">>;

export interface Lens {
  /** An object URL of the page as it is now; null when there is no browser task. */
  url: string | null;
  /** The browser step has started and no picture has come yet: the frame shows it is opening. */
  loading: boolean;
  minimized: boolean;
  setMinimized: (on: boolean) => void;
  large: boolean;
  setLarge: (on: boolean) => void;
}

/**
 * The page Enzo's browser step is on, looked at every 2 seconds while `on`, `shown` (the chat is
 * on screen) and the tab is shown. Leaving the chat stops the looking but keeps the picture and
 * the minimized or large state; coming back looks at once. A busy step or a 429 keeps the last
 * picture; no browser task (null) hides it. Each picture is an object URL, and the one it
 * replaces is revoked.
 */
export function useLens(client: LensClient, chat: string, on: boolean, shown = true): Lens {
  const [url, setUrl] = useState<string | null>(null);
  // Whether the gateway has answered since the step started (a picture, or no browser task).
  const [answered, setAnswered] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [large, setLarge] = useState(false);
  const current = useRef<string | null>(null);
  const show = (next: string | null) => {
    if (current.current) URL.revokeObjectURL(current.current);
    current.current = next;
    setUrl(next);
  };
  // biome-ignore lint/correctness/useExhaustiveDependencies: `show` only touches refs and state setters
  useEffect(() => {
    const preview = client.browserPreview?.bind(client);
    if (!on || !shown || !chat || !preview) return;
    let live = true;
    let busy = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      // A hidden tab asks for nothing; coming back looks at once (below).
      if (document.hidden) return;
      busy = true;
      try {
        const blob = await preview(chat);
        if (live) {
          show(blob ? URL.createObjectURL(blob) : null);
          setAnswered(true);
        }
      } catch {
        // busy or too soon: the last picture stays
      }
      busy = false;
      if (live) timer = setTimeout(() => void look(), LENS_MS);
    };
    const back = () => {
      if (document.hidden || busy || !live) return;
      clearTimeout(timer);
      void look();
    };
    document.addEventListener("visibilitychange", back);
    void look();
    return () => {
      live = false;
      document.removeEventListener("visibilitychange", back);
      clearTimeout(timer);
    };
  }, [client, chat, on, shown]);
  // A new chat or the end of the browser task drops the picture and its state.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs its cleanup when the chat or task changes
  useEffect(
    () => () => {
      show(null);
      setAnswered(false);
      setMinimized(false);
      setLarge(false);
    },
    [chat, on],
  );
  const loading = on && !answered && Boolean(client.browserPreview);
  return { url, loading, minimized, setMinimized, large, setLarge };
}

/** Look-only: no pointer or key event reaches the page. */
function Picture({ url }: { url: string }) {
  return <img className="lens-img" src={url} alt={ALT} draggable={false} />;
}

/** Before the first picture: the frame, with Enzo's mark breathing in the middle. */
function Opening() {
  return (
    <div className="lens-opening" role="status">
      <img className="mark" src="/enzo.svg" alt="" draggable={false} />
      <span className="shimmer">Opening the browser…</span>
    </div>
  );
}

/** The 4:3 frame in the thread, with Minimize and Stop inside its bottom-right corner. While
 * the step opens the browser and no picture has come, the frame is already there, waiting. */
export function LensFrame({ lens, onStop }: { lens: Lens; onStop: () => void }) {
  const shown = (Boolean(lens.url) || lens.loading) && !lens.minimized;
  const frame = useRef<HTMLElement>(null);
  useEffect(() => {
    // The frame comes in below the thread's end: bring it into view once.
    if (shown) frame.current?.scrollIntoView?.({ block: "nearest" });
  }, [shown]);
  if (!shown) return null;
  return (
    <figure ref={frame} className="lens-frame" aria-label="Browser">
      {lens.url ? <Picture url={lens.url} /> : <Opening />}
      <div className="lens-actions">
        <button
          type="button"
          className="round small"
          aria-label="Minimize"
          onClick={() => lens.setMinimized(true)}
        >
          <Icon name="down" />
        </button>
        <button type="button" className="round small" aria-label="Stop" onClick={onStop}>
          <span className="stop-square" aria-hidden="true" />
        </button>
      </div>
    </figure>
  );
}

function Large({ url, onClose }: { url: string; onClose: () => void }) {
  useDismiss(onClose);
  return createPortal(
    <div className="layer lens-large" role="dialog" aria-modal="true" aria-label="Browser">
      <button
        type="button"
        className="thread-scrim"
        aria-label="Close the browser view"
        tabIndex={-1}
        onClick={onClose}
      />
      <figure className="lens-frame big">
        <Picture url={url} />
        <button type="button" className="round lens-x" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </figure>
    </div>,
    document.body,
  );
}

/**
 * Minimized: a 46px round lens beside the composer. While the task waits for the user's yes
 * it is filled with the attention colour and shows a white triangle. Clicking opens it large.
 */
export function LensButton({ lens, attention }: { lens: Lens; attention: boolean }) {
  if (!lens.minimized || !(lens.url || lens.loading)) return null;
  const { url } = lens;
  return (
    <>
      <button
        type="button"
        className={attention ? "lens-dot attention" : url ? "lens-dot" : "lens-dot opening"}
        aria-label={attention ? "Open the browser: it needs you" : "Open the browser"}
        // No picture yet: the frame comes back in the thread instead of opening large.
        onClick={() => (url ? lens.setLarge(true) : lens.setMinimized(false))}
      >
        {url ? <img src={url} alt="" draggable={false} /> : <img src="/enzo.svg" alt="" />}
        {attention && (
          <span className="tri" aria-hidden="true">
            △
          </span>
        )}
      </button>
      {lens.large && url && <Large url={url} onClose={() => lens.setLarge(false)} />}
    </>
  );
}
