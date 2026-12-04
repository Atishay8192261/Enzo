import { dollarWords, reasonOf } from "@enzo/chat";
import type { GatewayClient, VoiceStatus } from "@enzo/sdk";
import { useEffect, useRef, useState } from "react";

export type VoiceClient = Pick<GatewayClient, "voice" | "transcribe">;

/** A note stops on its own after this long, so a forgotten microphone never runs on. */
export const MAX_MS = 10 * 60_000;

type Phase = "idle" | "starting" | "recording" | "transcribing";

/** "0:07", "12:30". */
export function clock(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Who turns the note into text and what it costs, before the user starts (ADR 0052). */
export function voiceTitle(status: VoiceStatus | null): string {
  if (!status) return "Speak a message";
  if (!status.available) return status.reason ?? "Voice notes are not available.";
  const price = status.per_minute_usd === null ? "" : `, ${perMinute(status.per_minute_usd)}`;
  return `Speak a message: ${status.account ?? "your account"} turns it into text${price}`;
}

/** "$0.0045 a minute": cents are rounded only from a cent up. */
function perMinute(usd: number): string {
  return `${usd > 0 && usd < 0.01 ? `$${Number(usd.toPrecision(2))}` : dollarWords(usd)} a minute`;
}

function micProblem(err: unknown): string {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError")
    return "Enzo may not use the microphone: allow it in this site's settings in the browser.";
  if (name === "NotFoundError") return "No microphone found.";
  return `The microphone did not start: ${reasonOf(err)}`;
}

/**
 * The microphone button: record, then the words land in the message box to check before
 * sending. The audio goes to the user's own account once and is never kept.
 */
export function VoiceButton({
  client,
  disabled,
  onText,
  onError,
  onBusy,
}: {
  client: VoiceClient;
  disabled: boolean;
  /** The words, once; the message box gets them (they are never sent on their own). */
  onText: (text: string) => void;
  onError: (message: string | null) => void;
  /** Recording or turning into text: sending waits. */
  onBusy: (busy: boolean) => void;
}) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [started, setStarted] = useState(0);
  const [now, setNow] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  // Claimed at once on a press, before any await: a second press never opens a second
  // microphone that no Stop could reach.
  const starting = useRef(false);
  const gone = useRef(false);
  // The handlers of the latest render: a recording outlives the render that started it.
  const latest = useRef({ onText, onError, onBusy });
  latest.current = { onText, onError, onBusy };

  useEffect(() => {
    client.voice().then(setStatus, () => {});
  }, [client]);

  useEffect(() => {
    if (phase !== "recording") return;
    const tick = setInterval(() => {
      setNow(Date.now());
      if (Date.now() - started >= MAX_MS) recorder.current?.stop();
    }, 250);
    return () => clearInterval(tick);
  }, [phase, started]);

  // Leaving the page (or the app closing) lets the microphone go. Set again on each mount:
  // React's StrictMode unmounts and mounts once more in development.
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true; // a microphone that opens after this is let go at once
      const r = recorder.current;
      if (r && r.state !== "inactive") {
        r.onstop = null;
        r.stop();
      }
      for (const t of r?.stream.getTracks() ?? []) t.stop();
    };
  }, []);

  const setBusy = (next: Phase) => {
    setPhase(next);
    latest.current.onBusy(next !== "idle");
  };

  const send = async (audio: Blob) => {
    // The words go to the chat open when the recording ended, even if the user moves on.
    const to = latest.current;
    setBusy("transcribing");
    try {
      const said = await client.transcribe(audio);
      if (said.text) to.onText(said.text);
      else to.onError("Enzo heard no words in that recording.");
    } catch (err) {
      to.onError(`That voice note did not become text: ${reasonOf(err)}`);
    } finally {
      setBusy("idle");
    }
  };

  /** The microphone, once voice notes are known to work here; null: said why. */
  const open = async (): Promise<MediaStream | null> => {
    // Asked again each time: a key connected or disconnected since (here or elsewhere) counts,
    // and the microphone never opens for a recording that cannot become text.
    const known = await client.voice().catch(() => status);
    setStatus(known);
    if (!known?.available) {
      onError(known?.reason ?? "Voice notes are not available.");
      return null;
    }
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onError("This browser cannot record here: open Enzo on localhost or over https.");
      return null;
    }
    if (gone.current) return null;
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      onError(micProblem(err));
      return null;
    }
  };

  const start = async () => {
    if (starting.current || recorder.current) return; // one recording at a time
    starting.current = true;
    setPhase("starting");
    onError(null);
    try {
      const stream = await open();
      if (!stream) return;
      if (gone.current) {
        for (const t of stream.getTracks()) t.stop();
        return;
      }
      const r = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };
      r.onstop = () => {
        for (const t of stream.getTracks()) t.stop();
        recorder.current = null;
        void send(new Blob(chunks, { type: r.mimeType }));
      };
      recorder.current = r;
      r.start();
      const at = Date.now();
      setStarted(at);
      setNow(at);
      setBusy("recording");
    } finally {
      starting.current = false;
      setPhase((p) => (p === "starting" ? "idle" : p));
    }
  };

  if (phase === "recording")
    return (
      <button
        type="button"
        className="voice recording"
        aria-label="Stop recording"
        title="Stop recording: the words go in the message box"
        onClick={() => recorder.current?.stop()}
      >
        <span aria-hidden="true">■</span> {clock(now - started)}
      </button>
    );
  return (
    <button
      type="button"
      className="voice ghost"
      aria-label={phase === "transcribing" ? "Turning the voice note into text" : "Voice note"}
      title={voiceTitle(status)}
      aria-busy={phase !== "idle"}
      disabled={disabled || phase !== "idle"}
      onClick={() => void start()}
    >
      {phase === "transcribing" ? "…" : <MicIcon />}
    </button>
  );
}

function MicIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
      <path
        fill="currentColor"
        d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2Z"
      />
    </svg>
  );
}
