import type { GatewayClient } from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Shell.tsx";
import { useDismiss } from "./Thread.tsx";

/** After no picture (no browser task, or a page that cannot be shown now), look again this much
 * later. After a picture the next is asked for at once: the gateway sets the pace (ADR 0099). */
export const RETRY_MS = 250;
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
  /** The user has taken control of the browser: the preview stops looking until they hand back. */
  controlling: boolean;
  setControlling: (on: boolean) => void;
}

/**
 * The page Enzo's browser step is on, moving as it works, while `on`, `shown` (the chat is on
 * screen) and the tab is shown. Leaving the chat stops the looking but keeps the picture and
 * the minimized or large state; coming back looks at once. A page that cannot be shown keeps the last
 * picture; no browser task (null) hides it. Each picture is an object URL, and the one it
 * replaces is revoked.
 */
export function useLens(client: LensClient, chat: string, on: boolean, shown = true): Lens {
  const [url, setUrl] = useState<string | null>(null);
  // Whether the gateway has answered since the step started (a picture, or no browser task).
  const [answered, setAnswered] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [large, setLarge] = useState(false);
  const [controlling, setControlling] = useState(false);
  const current = useRef<string | null>(null);
  const show = (next: string | null) => {
    if (current.current) URL.revokeObjectURL(current.current);
    current.current = next;
    setUrl(next);
  };
  // biome-ignore lint/correctness/useExhaustiveDependencies: `show` only touches refs and state setters
  useEffect(() => {
    const preview = client.browserPreview?.bind(client);
    if (!on || !shown || !chat || !preview || controlling) return;
    let live = true;
    let busy = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      // A hidden tab asks for nothing; coming back looks at once (below).
      if (document.hidden) return;
      busy = true;
      let next = RETRY_MS;
      try {
        const blob = await preview(chat);
        if (live) {
          show(blob ? URL.createObjectURL(blob) : null);
          setAnswered(true);
          if (blob) next = 0;
        }
      } catch {
        // the page cannot be shown now: the last picture stays
      }
      busy = false;
      if (live) timer = setTimeout(() => void look(), next);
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
  }, [client, chat, on, shown, controlling]);
  // A new chat or the end of the browser task drops the picture and its state.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs its cleanup when the chat or task changes
  useEffect(
    () => () => {
      show(null);
      setAnswered(false);
      setMinimized(false);
      setLarge(false);
      setControlling(false);
    },
    [chat, on],
  );
  const loading = on && !answered && Boolean(client.browserPreview);
  return { url, loading, minimized, setMinimized, large, setLarge, controlling, setControlling };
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

/** Opens control of the browser (ADR 0111): only on a picture, so only on an approved page. */
function TakeControlButton({ lens }: { lens: Lens }) {
  return (
    <button
      type="button"
      className="lens-take"
      onClick={() => {
        lens.setLarge(false);
        lens.setControlling(true);
      }}
    >
      Take control
    </button>
  );
}

/** The 4:3 frame in the thread, with Minimize and Stop inside its bottom-right corner (and Take
 * control, when `control` is on). While the step opens the browser and no picture has come, the
 * frame is already there, waiting. */
export function LensFrame({
  lens,
  onStop,
  control = false,
}: {
  lens: Lens;
  onStop: () => void;
  control?: boolean;
}) {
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
        {control && lens.url && <TakeControlButton lens={lens} />}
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

function Large({ lens, url, control }: { lens: Lens; url: string; control: boolean }) {
  const onClose = () => lens.setLarge(false);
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
        {control && (
          <div className="lens-actions">
            <TakeControlButton lens={lens} />
          </div>
        )}
      </figure>
    </div>,
    document.body,
  );
}

/**
 * Minimized: a 46px round lens beside the composer. While the task waits for the user's yes
 * it is filled with the attention colour and shows a white triangle. Clicking opens it large.
 */
export function LensButton({
  lens,
  attention,
  control = false,
}: {
  lens: Lens;
  attention: boolean;
  control?: boolean;
}) {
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
      {lens.large && url && <Large lens={lens} url={url} control={control} />}
    </>
  );
}
