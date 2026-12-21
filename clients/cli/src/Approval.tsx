import {
  describeApproval,
  diffLine,
  isDiff,
  type PendingApproval,
  sessionChoice,
  showExactly,
} from "@enzo/chat";
import { siteName } from "./SignInPrompt.tsx";
import { COLOR } from "./theme.ts";

/**
 * The exact action waiting for a yes or no, with its exact arguments (spec §12.3). `urgent`: in
 * a browser or computer task, where the user watches the app, the card stands out (#87).
 */
export function ApprovalCard({
  approval,
  urgent = false,
}: {
  approval: PendingApproval;
  urgent?: boolean;
}) {
  if (approval.login) return <SignInCard approval={approval} urgent={urgent} />;
  return (
    <box
      border
      borderStyle={urgent ? "double" : "rounded"}
      borderColor={COLOR.warn}
      title={urgent ? " Enzo is waiting for your OK " : " Approve this action? "}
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
      <text fg={COLOR.dim}>
        Exact details: {showExactly(JSON.stringify(approval.arguments, null, 2), DETAIL_CHARS)}
      </text>
      {approval.detail ? <Detail text={approval.detail} /> : null}
      <text>
        <span fg={COLOR.ok}>y</span> + enter approves once · <span fg={COLOR.error}>n</span> + enter
        declines · or type a new message instead
      </text>
      <SessionLine approval={approval} />
    </box>
  );
}

/**
 * A one-time sign-in card (ADR 0093): no saved login fits, so the user types one at a hidden
 * prompt. It goes to the gateway, which fills it once and keeps nothing; it never goes into the
 * chat or to the model. There is no "for this session": each sign-in asks.
 */
function SignInCard({ approval, urgent }: { approval: PendingApproval; urgent: boolean }) {
  const site = siteName(approval.login?.site ?? null);
  return (
    <box
      border
      borderStyle={urgent ? "double" : "rounded"}
      borderColor={COLOR.warn}
      title={` Sign in to ${site}? `}
      paddingLeft={1}
      paddingRight={1}
      marginTop={1}
      flexDirection="column"
      flexShrink={0}
    >
      <text>
        <strong>{describeApproval(approval)}</strong>
      </text>
      <text fg={COLOR.dim}>
        Enzo fills this in once on {site}, then forgets it. It isn't saved, and Enzo never sees it.
      </text>
      <text fg={COLOR.dim}>
        Exact details: {showExactly(JSON.stringify(approval.arguments, null, 2), DETAIL_CHARS)}
      </text>
      <text>
        <span fg={COLOR.ok}>y</span> + enter to type your username and password (hidden) ·{" "}
        <span fg={COLOR.error}>n</span> + enter declines
      </text>
    </box>
  );
}

/** The most characters of a card's exact details: past them, its start and end show. */
const DETAIL_CHARS = 1500;

/** The third choice (ADR 0049): `s` approves for this session, or why it is not offered. */
function SessionLine({ approval }: { approval: PendingApproval }) {
  const choice = sessionChoice(approval);
  if (!choice.enabled) return <text fg={COLOR.dim}>s: {choice.label}</text>;
  return (
    <text>
      <span fg={COLOR.accent}>s</span> + enter approves for this session: {approval.session}
    </text>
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

export { isDiff };

/** The color of one diff line. */
export function diffColor(line: string): string {
  return DIFF_COLOR[diffLine(line)];
}

const DIFF_COLOR = {
  added: COLOR.ok,
  removed: COLOR.error,
  hunk: COLOR.accent,
  file: COLOR.dim,
  context: COLOR.dim,
};

/** The first lines of a long detail (a diff): the exact action above it stays on screen. */
export function clip(text: string, lines: number): string {
  const all = text.split("\n");
  return all.length <= lines
    ? text
    : `${all.slice(0, lines).join("\n")}\n… ${all.length - lines} more lines`;
}
