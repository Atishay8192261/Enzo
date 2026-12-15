import { useKeyboard, useRenderer, useTerminalDimensions } from "@opentui/react";
import { useState } from "react";
import { bg, COLOR, fg, panel } from "./theme.ts";

export interface Choice {
  label: string;
  description?: string;
  /** The command line it runs, e.g. "/model fast". */
  value: string;
  /** A heading above the first choice of each group. */
  group?: string;
  /** Shown dim: it works only after something else (an account) is connected. */
  muted?: boolean;
  /** Tells apart choices that run the same command (two feed items open the same chat). */
  key?: string;
  /** Words the filter also matches, not shown: what a cut label left out. */
  search?: string;
}

const ROWS = 12;

function fit(text: string, room: number): string {
  return text.length > room ? `${text.slice(0, Math.max(0, room - 1)).trimEnd()}…` : text;
}

/**
 * A list over the chat, like OpenCode's dialogs: type to filter, Up/Down and Enter to pick,
 * Esc to close (#35). Used for the command palette, the model picker and account pickers.
 */
export function Picker({
  title,
  choices,
  onPick,
  onClose,
  onLeave,
  about,
}: {
  title: string;
  /** Shown whole above the list (rows are one line each): what the choices are about. */
  about?: string | undefined;
  choices: Choice[];
  onPick: (choice: Choice) => void;
  onClose: () => void;
  /** Typing that is not a filter (a "/command", or Enter on "Nothing matches"): close and give
   * the text back to the chat input (#93). */
  onLeave?: (typed: string) => void;
}) {
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState(0);
  const { width } = useTerminalDimensions();
  const { themeMode } = useRenderer();
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = choices.filter((c) => {
    const hay =
      `${c.label} ${c.description ?? ""} ${c.group ?? ""} ${c.search ?? ""}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
  const at = Math.min(selected, Math.max(0, shown.length - 1));
  // A list of plain choices (yes / no) gives its labels the whole width.
  const wide = choices.every((c) => !c.description);

  useKeyboard((key) => {
    if (key.defaultPrevented) return;
    if (key.name === "escape") {
      key.preventDefault();
      return onClose();
    }
    if (key.name === "up" || key.name === "down") {
      key.preventDefault();
      if (shown.length === 0) return;
      const step = key.name === "up" ? -1 : 1;
      return setSelected((at + step + shown.length) % shown.length);
    }
    if (key.name === "return" || key.name === "kpenter") {
      key.preventDefault();
      const picked = shown[at];
      if (picked) onPick(picked);
      else if (filter.trim() && onLeave) onLeave(filter);
    }
  });

  // Rows are one line: what does not fit ends in "…", never stops mid-word with no sign of more.
  const frame = Math.min(76, width - 4);
  const labelRoom = wide ? frame - 6 : 27; // the border, the padding, the row's own padding
  const descriptionRoom = frame - 33;
  const start = Math.max(0, Math.min(at - ROWS + 1, shown.length - ROWS));
  const visible = shown.slice(start, start + ROWS);
  return (
    <box position="absolute" top={2} left={0} width="100%" alignItems="center" zIndex={100}>
      <box
        border
        borderStyle="rounded"
        borderColor={COLOR.accent}
        title={` ${title} `}
        width={frame}
        flexDirection="column"
        paddingLeft={1}
        paddingRight={1}
        backgroundColor={panel(themeMode)}
      >
        <input
          focused
          placeholder="Type to filter"
          placeholderColor={COLOR.faint}
          onInput={(value: string) => {
            if (value.startsWith("/") && onLeave) return onLeave(value);
            setFilter(value);
            setSelected(0);
          }}
        />
        <box height={1} />
        {about ? (
          <box marginBottom={1}>
            <text fg={COLOR.dim}>{about}</text>
          </box>
        ) : null}
        {visible.length === 0 ? <text fg={COLOR.dim}>Nothing matches.</text> : null}
        {visible.map((c, i) => {
          const on = start + i === at;
          const heading = c.group && c.group !== visible[i - 1]?.group ? c.group : null;
          return (
            <box key={c.key ?? c.value} flexDirection="column" flexShrink={0}>
              {heading ? (
                <text fg={COLOR.dim}>
                  <strong>{heading}</strong>
                </text>
              ) : null}
              <box
                flexDirection="row"
                {...bg(on ? COLOR.selectedBg : undefined)}
                paddingLeft={1}
                flexShrink={0}
              >
                <box
                  {...(wide ? { flexGrow: 1 } : { width: 28 })}
                  flexShrink={0}
                  overflow="hidden"
                  paddingRight={1}
                >
                  <text
                    {...fg(on ? COLOR.selectedFg : c.muted ? COLOR.dim : undefined)}
                    wrapMode="none"
                  >
                    {fit(c.label, labelRoom)}
                  </text>
                </box>
                <box flexGrow={1} flexShrink={1}>
                  <text fg={on ? COLOR.selectedFg : COLOR.dim} wrapMode="none">
                    {fit(c.description ?? "", descriptionRoom)}
                  </text>
                </box>
              </box>
            </box>
          );
        })}
        <box paddingTop={1}>
          <text fg={COLOR.faint}>↑↓ choose · enter pick · esc close</text>
        </box>
      </box>
    </box>
  );
}
