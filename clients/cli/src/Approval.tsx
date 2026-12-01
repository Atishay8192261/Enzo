import { describeApproval, type PendingApproval } from "@enzo/chat";
import { COLOR } from "./theme.ts";

/** The exact action waiting for a yes or no, with its exact arguments (spec §12.3). */
export function ApprovalCard({ approval }: { approval: PendingApproval }) {
  return (
    <box
      border
      borderStyle="rounded"
      borderColor={COLOR.warn}
      title=" Approve this action? "
      paddingLeft={1}
      paddingRight={1}
      marginTop={1}
      flexDirection="column"
      flexShrink={0}
    >
      <text>
        <strong>{describeApproval(approval)}</strong>
      </text>
      {approval.privacy.map((line) => (
        // What private detail this sends to someone else (ADR 0029): said before the details.
        <text key={line} fg={COLOR.warn}>
          ! {line}
        </text>
      ))}
      <text fg={COLOR.dim}>Exact details: {JSON.stringify(approval.arguments, null, 2)}</text>
      {approval.detail ? <Detail text={approval.detail} /> : null}
      <text>
        <span fg={COLOR.ok}>y</span> + enter approves · <span fg={COLOR.error}>n</span> + enter
        declines · or type a new message instead
      </text>
    </box>
  );
}

/** A detail under the action; a diff in it is colored, added lines green, removed red. */
function Detail({ text }: { text: string }) {
  const shown = clip(text, isDiff(text) ? 30 : 12).split("\n");
  if (!isDiff(text)) return <text fg={COLOR.dim}>{shown.join("\n")}</text>;
  return (
    <box flexDirection="column">
      {shown.map((line, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: lines of one fixed text
        <text key={i} fg={diffColor(line)}>
          {line || " "}
        </text>
      ))}
    </box>
  );
}

/** The detail holds a unified diff (a change to a file, a commit). */
export function isDiff(text: string): boolean {
  return /^(--- |\+\+\+ |@@ )/m.test(text) && /^@@ /m.test(text);
}

/** The color of one diff line. */
export function diffColor(line: string): string {
  if (line.startsWith("+++") || line.startsWith("---")) return COLOR.dim;
  if (line.startsWith("+")) return COLOR.ok;
  if (line.startsWith("-")) return COLOR.error;
  if (line.startsWith("@@")) return COLOR.accent;
  return COLOR.dim;
}

/** The first lines of a long detail (a diff): the exact action above it stays on screen. */
export function clip(text: string, lines: number): string {
  const all = text.split("\n");
  return all.length <= lines
    ? text
    : `${all.slice(0, lines).join("\n")}\n… ${all.length - lines} more lines`;
}
