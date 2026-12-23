import { useState } from "react";

/** Where feedback goes: Enzo's own issue tracker. */
export const FEEDBACK_REPO = "https://github.com/Atishay8192261/enzo";

type Kind = "bug" | "other";

/** GitHub refuses addresses much past 8 KB; the prefilled report is cut to stay under this. */
const MAX_URL = 7500;

/**
 * The prefilled "new issue" address for this feedback. Enzo never posts it: the user reads it on GitHub,
 * adds a screenshot if they like, and submits it themselves (ADR 0106).
 */
export function feedbackUrl(kind: Kind, text: string, version: string | null): string {
  const build = (said: string) => {
    const first = (said.split("\n")[0] ?? "").slice(0, 80);
    const title = `${kind === "bug" ? "Bug" : "Feedback"}: ${first}`;
    const body = [
      said,
      "",
      "---",
      `Enzo ${version ?? "(version unknown)"} · sent from Settings > About Enzo`,
    ].join("\n");
    // No labels: a label the repo lacks, or one the user may not set, could make GitHub drop it
    // or refuse the form. The title's "Bug:" or "Feedback:" says the kind either way.
    const q = new URLSearchParams({ title, body });
    return `${FEEDBACK_REPO}/issues/new?${q.toString()}`;
  };
  let said = text.trim();
  let url = build(said);
  while (url.length > MAX_URL && said.length > 0) {
    // Cut by the overshoot (at least a tenth), in characters, and say that it was cut.
    said = said.slice(
      0,
      Math.max(0, Math.min(said.length - (url.length - MAX_URL), Math.floor(said.length * 0.9))),
    );
    url = build(`${said}\n\n(cut to fit; paste the rest on GitHub)`);
  }
  return url;
}

/** Send feedback, from About Enzo: a bug or anything else, opened as a GitHub issue for the user to post. */
export function Feedback({ version }: { version: string | null }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<Kind>("bug");
  const [text, setText] = useState("");
  if (!open)
    return (
      <button type="button" onClick={() => setOpen(true)}>
        Send feedback
      </button>
    );
  const ready = text.trim().length > 0;
  return (
    <section className="feedback" aria-label="Send feedback">
      <h3>Send feedback</h3>
      <p className="muted">
        Enzo is early, so some things break or feel off. Say what happened. It opens on GitHub,
        where you can add a screenshot and post it yourself.
      </p>
      <fieldset className="modes" aria-label="Kind">
        <button type="button" aria-pressed={kind === "bug"} onClick={() => setKind("bug")}>
          Bug
        </button>
        <button type="button" aria-pressed={kind === "other"} onClick={() => setKind("other")}>
          Other
        </button>
      </fieldset>
      <textarea
        aria-label="Feedback"
        rows={7}
        value={text}
        placeholder={
          kind === "bug"
            ? "What were you doing, and what happened?"
            : "What would you like to tell us?"
        }
        onChange={(e) => setText(e.target.value)}
      />
      <div className="feedback-actions">
        <button type="button" className="link" onClick={() => setOpen(false)}>
          Cancel
        </button>
        {ready ? (
          <a
            className="button primary"
            href={feedbackUrl(kind, text, version)}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open on GitHub
          </a>
        ) : (
          <button type="button" className="primary" disabled>
            Open on GitHub
          </button>
        )}
      </div>
    </section>
  );
}
