import { type MessageDraft, type WaitingItem, waitingWords } from "@enzo/chat";
import { bg, COLOR } from "./theme.ts";

/** Rows shown at most; the list scrolls with the picked one. */
const ROWS = 6;

/** What the message box's keys do to the waiting messages. */
export interface WaitingKeys {
  items: readonly WaitingItem[];
  /** The row the keys act on, by its message's id; null: none is picked. */
  picked: string | null;
  pick: (id: string | null) => void;
  /** Out of the line and back to edit; null: Enzo has it already. */
  edit: (id: string) => Promise<MessageDraft | null>;
  remove: (id: string) => void;
  move: (id: string, by: -1 | 1) => void;
}

const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

/** Narrower than this, the words are shorter, so that the message still shows. */
const NARROW = 78;

function when(item: WaitingItem, streaming: boolean, width: number): string {
  if (item.unsent !== undefined) return "not sent"; // why has a line of its own
  if (width >= NARROW) return lower(waitingWords(item, streaming));
  return !streaming ? "after you answer" : item.later ? "when Enzo is done" : "joins this job";
}

/** A message on one line: its first line, cut where it has to be. */
function line(text: string, width: number): string {
  const [first = "", ...more] = text.trim().split("\n");
  const cut = first.length > width || more.length > 0;
  return cut ? `${first.slice(0, Math.max(1, width - 1))}…` : first;
}

/**
 * What the user sent while Enzo works and he has not started on (ADR 0117), in the order it goes.
 * ↑ in an empty message box picks one; the keys that change it are said under the list.
 */
export function Waiting({
  items,
  picked,
  streaming,
  width,
}: {
  items: readonly WaitingItem[];
  picked: string | null;
  streaming: boolean;
  /** How many columns the list has. */
  width: number;
}) {
  const at = items.findIndex((i) => i.id === picked);
  const start = Math.max(0, Math.min(at < 0 ? 0 : at - ROWS + 1, items.length - ROWS));
  const shown = items.slice(start, start + ROWS);
  const said = shown.map((i) => when(i, streaming, width));
  // The words of when it goes stand in one column, after the longest message there is room for.
  const room = Math.max(12, width - 10 - Math.max(...said.map((s) => s.length)));
  const texts = shown.map((i) => line(i.text || "[image]", room));
  const column = Math.max(...texts.map((t) => t.length));
  const keys =
    width >= NARROW
      ? "↑ pick one · enter edits it · shift+↑↓ moves it · del removes it"
      : "↑ pick · enter edit · shift+↑↓ move · del remove";
  const hidden = items.length - shown.length;
  return (
    <box flexDirection="column" paddingLeft={1} marginTop={1} flexShrink={0}>
      <text fg={COLOR.accent} wrapMode="none">
        ↳ Waiting ({items.length})
      </text>
      {shown.map((item, n) => {
        const on = item.id === picked;
        const words = item.unsent === undefined ? COLOR.dim : COLOR.error;
        return (
          <box
            key={item.id}
            flexDirection="column"
            {...bg(on ? COLOR.selectedBg : undefined)}
            flexShrink={0}
          >
            <text wrapMode="none" {...(on ? { fg: COLOR.selectedFg } : {})}>
              {`${on ? "›" : " "} ${String(start + n + 1).padEnd(2)} ${(texts[n] ?? "").padEnd(column)}   `}
              <span fg={on ? COLOR.selectedFg : words}>{said[n]}</span>
            </text>
            {item.unsent && <text fg={COLOR.error}>{`     ${item.unsent}`}</text>}
          </box>
        );
      })}
      <text fg={COLOR.dim} wrapMode="none">
        {`  ${hidden > 0 ? `${hidden} more · ` : ""}${keys}`}
      </text>
    </box>
  );
}
