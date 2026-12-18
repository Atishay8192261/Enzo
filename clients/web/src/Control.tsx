import {
  type BrowserControl,
  type BrowserInput,
  type GatewayClient,
  GatewayError,
} from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Shell.tsx";

export type ControlClient = Partial<
  Pick<
    GatewayClient,
    "takeBrowserControl" | "browserControlFrame" | "browserControlInput" | "handBackBrowser"
  >
>;

/** The next frame is asked for this long after the last one came (the server's floor is 0.2 s). */
export const FRAME_MS = 250;
/** The time left is shown once control ends in less than this. */
const WARN_S = 60;
/** The server takes at most this much text at once. */
const MAX_TEXT = 500;
/** Keys sent to the page as keys; anything else printable is typed as text (ADR 0111). */
const KEYS = new Set([
  "Enter",
  "Tab",
  "Backspace",
  "Delete",
  "Escape",
  "ArrowUp",
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

type Phase =
  | { at: "starting" }
  | { at: "on"; held: BrowserControl }
  | { at: "ended"; why: string }
  | { at: "failed"; why: string };

/** The server's own words from a refusal, without the path and status in front. */
export function reason(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err);
  const said = text.replace(/^.*?HTTP \d+: ?/, "").trim() || "Something went wrong";
  return said.charAt(0).toUpperCase() + said.slice(1);
}

const offSite = (err: unknown) =>
  err instanceof GatewayError && err.status === 409 && /not an approved site/.test(err.message);
const lost = (err: unknown) =>
  err instanceof GatewayError &&
  (err.status === 404 || (err.status === 409 && /do not have control/.test(err.message)));

/** One key press as the server names it, or null when it is not one the page may get. */
export function keyName(e: Pick<KeyboardEvent, "key" | "shiftKey">): string | null {
  if (e.key === "Tab") return e.shiftKey ? "Shift+Tab" : "Tab";
  return KEYS.has(e.key) ? e.key : null;
}

/**
 * The user drives Enzo's browser for a step only they can do, then hands it back (ADR 0111).
 * Starts control on mount; hands back on Hand back, on close, and when unmounted. Frames are
 * asked for one after another, no faster than `FRAME_MS`; each click, key or piece of text is sent
 * on its own, in order. Nothing seen or typed is kept here beyond the current frame.
 */
export function TakeControl({
  client,
  chat,
  onEnd,
}: {
  client: ControlClient;
  chat: string;
  onEnd: () => void;
}) {
  const [phase, setPhase] = useState<Phase>({ at: "starting" });
  const [frame, setFrame] = useState<string | null>(null);
  const [away, setAway] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const held = phase.at === "on" ? phase.held : null;
  const control = held?.control ?? null;
  const img = useRef<HTMLImageElement>(null);
  const keys = useRef<HTMLTextAreaElement>(null);
  const queue = useRef<BrowserInput[]>([]);
  const sending = useRef(false);
  const lastInput = useRef(0);
  const started = useRef(0);
  const current = useRef<string | null>(null);
  // A tap on a phone does not open the keyboard; the Keyboard button does.
  const touch = useRef(false);

  const showFrame = (next: string | null) => {
    if (current.current) URL.revokeObjectURL(current.current);
    current.current = next;
    setFrame(next);
  };

  // Start control once; hand back when this view goes away for any reason.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once per chat
  useEffect(() => {
    let live = true;
    let taken: string | null = null;
    const take = client.takeBrowserControl?.bind(client);
    if (!take) {
      setPhase({ at: "failed", why: "Taking control isn't available here." });
      return;
    }
    take(chat).then(
      (h) => {
        taken = h.control;
        if (!live) {
          void client.handBackBrowser?.(chat).catch(() => {});
          return;
        }
        started.current = Date.now();
        lastInput.current = started.current;
        setPhase({ at: "on", held: h });
        keys.current?.focus({ preventScroll: true });
      },
      (err) => live && setPhase({ at: "failed", why: reason(err) }),
    );
    return () => {
      live = false;
      if (taken) void client.handBackBrowser?.(chat).catch(() => {});
      showFrame(null);
    };
  }, [client, chat]);

  // Frames, one after another, while control is on.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `showFrame` only touches refs and state setters
  useEffect(() => {
    const get = client.browserControlFrame?.bind(client);
    if (!control || !get) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      try {
        const blob = await get(chat, control);
        if (!live) return;
        showFrame(URL.createObjectURL(blob));
        setAway(false);
      } catch (err) {
        if (!live) return;
        if (offSite(err)) setAway(true);
        else if (lost(err)) {
          setPhase({ at: "ended", why: "Control ended, so Enzo has the browser again." });
          return;
        }
        // too soon or busy: the last frame stays
      }
      if (live) timer = setTimeout(() => void look(), FRAME_MS);
    };
    void look();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [client, chat, control]);

  // The time left, once it is short.
  useEffect(() => {
    if (!held) return;
    const tick = () => {
      const now = Date.now();
      const ends = Math.min(
        lastInput.current + held.idle_s * 1000,
        started.current + held.max_s * 1000,
      );
      const s = Math.max(0, Math.round((ends - now) / 1000));
      setLeft(s < WARN_S ? s : null);
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [held]);

  /** Sends what is waiting, one request at a time and in order. Text typed while a request is
   * out joins the text waiting, and so do scrolls, so a fast typist is not slowed by the round
   * trip. */
  const pump = async () => {
    const send = client.browserControlInput?.bind(client);
    if (sending.current || !control || !send) return;
    sending.current = true;
    while (queue.current.length > 0) {
      const next = queue.current.shift() as BrowserInput;
      try {
        await send(chat, control, next);
        lastInput.current = Date.now();
        setNote(null);
      } catch (err) {
        if (offSite(err)) setAway(true);
        else if (lost(err)) {
          queue.current = [];
          setPhase({ at: "ended", why: "Control ended, so Enzo has the browser again." });
        } else setNote(reason(err));
      }
    }
    sending.current = false;
  };

  const push = (input: BrowserInput) => {
    const q = queue.current;
    const last = q[q.length - 1];
    if (input.kind === "type" && last?.kind === "type" && last.text.length < MAX_TEXT) {
      const room = MAX_TEXT - last.text.length;
      last.text += input.text.slice(0, room);
      if (input.text.length > room) q.push({ kind: "type", text: input.text.slice(room) });
    } else if (input.kind === "scroll" && last?.kind === "scroll") {
      last.dx = clamp(last.dx + input.dx, 3000);
      last.dy = clamp(last.dy + input.dy, 3000);
    } else if (input.kind === "type" && input.text.length > MAX_TEXT) {
      for (let i = 0; i < input.text.length; i += MAX_TEXT)
        q.push({ kind: "type", text: input.text.slice(i, i + MAX_TEXT) });
    } else q.push(input);
    void pump();
  };

  /** A point on the picture, in the page's CSS pixels (frames come at that scale). */
  const point = (clientX: number, clientY: number) => {
    const el = img.current;
    if (!el?.naturalWidth) return null;
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    const x = ((clientX - box.left) / box.width) * el.naturalWidth;
    const y = ((clientY - box.top) / box.height) * el.naturalHeight;
    if (x < 0 || y < 0 || x >= el.naturalWidth || y >= el.naturalHeight) return null;
    return { x: Math.round(x), y: Math.round(y) };
  };

  const handBack = async () => {
    try {
      await client.handBackBrowser?.(chat);
    } catch {
      // ended already, or the gateway is gone: the server ends control by itself in time
    }
    onEnd();
  };

  const back = () => push({ kind: "back" });

  const layer = (
    <div
      className="layer lens-large control"
      role="dialog"
      aria-modal="true"
      aria-label="Control of Enzo's browser"
    >
      <div className="thread-scrim" aria-hidden="true" />
      <figure className={held ? "lens-frame big control-frame on" : "lens-frame big control-frame"}>
        <div className="control-bar">
          {held ? (
            <>
              <span className="control-live" aria-hidden="true" />
              <span className="control-title">
                <strong>You're in control</strong>
                <span className="muted"> on {held.site}</span>
              </span>
              {left !== null && (
                <span className="control-left" role="timer">
                  {`${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`} left
                </span>
              )}
              <button type="button" className="round small" aria-label="Back" onClick={back}>
                <Icon name="back" />
              </button>
              <button
                type="button"
                className="control-type"
                onClick={() => keys.current?.focus({ preventScroll: true })}
              >
                Type
              </button>
              <button type="button" className="primary" onClick={() => void handBack()}>
                Hand back
              </button>
            </>
          ) : (
            <>
              <span className="control-title">
                <strong>{phase.at === "starting" ? "Taking control…" : "Control"}</strong>
              </span>
              <button type="button" className="primary" onClick={onEnd}>
                Close
              </button>
            </>
          )}
        </div>
        {phase.at === "failed" || phase.at === "ended" ? (
          <p className="control-message" role="alert">
            {phase.why}
          </p>
        ) : (
          // biome-ignore lint/a11y/useKeyWithClickEvents: keys go to the page through the text box below
          <div
            className={away ? "control-screen away" : "control-screen"}
            role="application"
            aria-label="Enzo's browser"
            onPointerDown={(e) => {
              touch.current = e.pointerType === "touch";
            }}
            onClick={(e) => {
              if (!touch.current) keys.current?.focus({ preventScroll: true });
              if (away || e.detail > 1) return;
              const at = point(e.clientX, e.clientY);
              if (at) push({ kind: "click", ...at, count: 1 });
            }}
            onDoubleClick={(e) => {
              if (away) return;
              const at = point(e.clientX, e.clientY);
              if (at) push({ kind: "click", ...at, count: 2 });
            }}
            onWheel={(e) => {
              if (away) return;
              const at = point(e.clientX, e.clientY);
              if (at)
                push({ kind: "scroll", ...at, dx: Math.round(e.deltaX), dy: Math.round(e.deltaY) });
            }}
          >
            {frame ? (
              <img
                ref={img}
                className="control-img"
                src={frame}
                alt="Enzo's browser, which you control now"
                draggable={false}
              />
            ) : (
              <div className="lens-opening" role="status">
                <img className="mark" src="/enzo.svg" alt="" draggable={false} />
              </div>
            )}
            {away && (
              <div className="control-away" role="alert">
                <p>
                  This site isn't one Enzo may use, so Chrome shows its own error page. Only Back
                  works here.
                </p>
                <button type="button" className="primary" onClick={back}>
                  Go back
                </button>
              </div>
            )}
          </div>
        )}
        {note && <p className="control-note error">{note}</p>}
        {held && (
          <p className="control-note">
            Password, card and code boxes stay black, even for you. A sign-in you make here stays in
            Enzo's browser.
          </p>
        )}
      </figure>
      {held && (
        <textarea
          ref={keys}
          className="control-keys"
          aria-label="Type into the page"
          autoCapitalize="off"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          onKeyDown={(e) => {
            if (e.metaKey || e.ctrlKey || e.altKey) return; // no shortcuts reach the page
            const key = keyName(e);
            if (!key) return;
            e.preventDefault();
            if (!away) push({ kind: "key", key });
          }}
          onInput={(e) => {
            const box = e.currentTarget;
            const text = box.value;
            box.value = "";
            const plain = text.replace(/\r?\n/g, "");
            if (plain && !away) push({ kind: "type", text: plain });
          }}
        />
      )}
    </div>
  );
  return createPortal(layer, document.body);
}

const clamp = (n: number, max: number) => Math.max(-max, Math.min(max, n));
