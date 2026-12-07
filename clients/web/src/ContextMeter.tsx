import { contextLines } from "@enzo/chat";
import type { ContextUse } from "@enzo/sdk";

/** From here the meter takes the warning look: a summary of older messages is near. */
const NEAR = 80;

/** How full the chat is (EZ-12): a small bar and its figure; the parts on hover and to readers. */
export function ContextMeter({ use }: { use: ContextUse }) {
  const lines = contextLines(use);
  return (
    <span
      className={use.percent >= NEAR ? "context-meter near" : "context-meter"}
      title={lines.join("\n")}
    >
      <meter
        aria-label="Context"
        aria-valuetext={lines.join(". ")}
        min={0}
        max={100}
        value={Math.min(100, Math.max(0, use.percent))}
      />
      <span className="figure" aria-hidden="true">
        {use.percent}%
      </span>
    </span>
  );
}
