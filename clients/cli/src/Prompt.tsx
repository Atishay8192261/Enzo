import { atWord, chooseFile, draftText, type MessageDraft } from "@enzo/chat";
import type { DeliveredFile, FoundFile } from "@enzo/sdk";
import {
  decodePasteBytes,
  type KeyBinding,
  type KeyEvent,
  stripAnsiSequences,
  type TextareaRenderable,
} from "@opentui/core";
import { useKeyboard, usePaste, useRenderer, useTerminalDimensions } from "@opentui/react";
import { type RefObject, useEffect, useMemo, useRef, useState } from "react";
import { COMMAND_LIST } from "./commands.ts";
import { type Sources, type Suggestion, suggest } from "./complete.ts";
import {
  type Attachment,
  chipText,
  documentPaths,
  type ImageAttacher,
  imagePaths,
  nextTag,
} from "./images.ts";
import { normalize, shouldCollapse, tagFor } from "./paste.ts";
import { insertMark, readDraft, restoreDraft } from "./promptDraft.ts";
import { bg, COLOR } from "./theme.ts";
import type { WaitingKeys } from "./Waiting.tsx";

/**
 * Enter sends. A new line: Shift+Enter or Option/Alt+Enter where the terminal reports them,
 * and Ctrl+J everywhere (it is a plain line feed in every terminal) (#35).
 */
export const PROMPT_KEYS: KeyBinding[] = [
  { name: "return", action: "submit" },
  { name: "kpenter", action: "submit" },
  { name: "return", shift: true, action: "newline" },
  { name: "return", meta: true, action: "newline" },
  { name: "linefeed", action: "newline" },
  { name: "j", ctrl: true, action: "newline" },
];

/**
 * What the line under the input says about new lines. Shift+Enter only where the terminal tells
 * it apart from Enter (the kitty keyboard protocol); a backslash before Enter works everywhere,
 * including macOS Terminal.app (#58).
 */
export const HINT_KITTY = "enter send · shift+enter new line";
export const HINT_PLAIN = "enter send · \\ then enter new line";

/** What it says while Enzo works (ADR 0117), as much as there is room for. */
export const HINTS_WORKING = [
  "enter adds it to this job · ctrl+s sends it later · esc stops Enzo and its helpers",
  "enter adds it to this job · ctrl+s later · esc stops",
  "enter add · ctrl+s later · esc stop",
];

const clipped = (s: string, n: number) =>
  s.length <= n ? s : `${s.slice(0, Math.max(0, n - 1))}…`;

/** The popup shows this many lines at most; it scrolls with the selection. */
const POPUP_ROWS = 8;

export interface PromptProps {
  focused: boolean;
  placeholder: string;
  /** Messages sent in this chat, oldest first: Up and Down bring them back. */
  history: readonly string[];
  sources: Sources;
  /** The message as written (pastes put back) and its attachments. `later`: when Enzo is done,
   * not into the job that runs. False keeps it in the input. */
  onSubmit: (draft: MessageDraft, later?: boolean) => boolean;
  /** Keeps a dragged file's or the clipboard's image (#53); without it, images are not taken. */
  images?: ImageAttacher;
  /** The chat's model can see images (else the chips say so before sending). */
  canSee?: boolean;
  /** Tells the user something about an image (it could not be attached, the clipboard has none). */
  onNotice?: (text: string, error?: boolean) => void;
  /** Text given back to the input (typed into a picker that closed); a new object each time. */
  restore?: { text: string } | null;
  /** The restored text is in the input: another input (the chat after the opening screen)
   * must not take it again. */
  onRestored?: () => void;
  /** How wide the box is, when it shares the screen. */
  columns?: number;
  /** Enzo works: a message sent now joins the job, or goes later. */
  working?: boolean;
  /** The messages that wait: ↑ in an empty input picks one (ADR 0117). */
  waiting?: WaitingKeys;
  /** Filled with a reader of what the input holds now (pastes put back). */
  typed?: RefObject<(() => string) | null>;
  /** Files to name after "@" (ADR 0076); without it, "@" is just text. */
  findFiles?: (q: string) => Promise<FoundFile[]>;
}

/** The popup's lines for the "@words" being typed: the files found for exactly those words. */
function fileChoices(text: string, found: Found): Suggestion[] {
  const q = atWord(text);
  if (q === null || found.q !== q) return [];
  return found.files.map((f) => ({
    value: chooseFile(text, f.path),
    label: `@${f.path}`,
    description: f.where,
    complete: false,
    file: f.path,
  }));
}

interface Found {
  q: string;
  files: FoundFile[];
}

/** Said under the chips when the chat's model cannot see images (issue #53: before sending). */
export const CANT_SEE = "The current model can't see images: choose one that can with /model.";

export function Prompt({
  focused,
  placeholder,
  history,
  sources,
  onSubmit,
  images,
  canSee = true,
  onNotice,
  restore,
  onRestored,
  columns,
  working = false,
  waiting,
  typed,
  findFiles,
}: PromptProps) {
  const renderer = useRenderer();
  const kitty = useKittyKeyboard(renderer);
  const area = useRef<TextareaRenderable | null>(null);
  const [text, setText] = useState("");
  // Up/Down through earlier messages: where we are, and what was typed before.
  const recall = useRef<{ at: number; draft: string } | null>(null);
  const [selected, setSelected] = useState(0);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [found, setFound] = useState<Found>({ q: "", files: [] });
  const at = findFiles ? atWord(text) : null;
  useEffect(() => {
    if (at === null || !findFiles) return;
    let current = true;
    const wait = setTimeout(() => {
      findFiles(at).then(
        (files) => current && setFound({ q: at, files }),
        () => current && setFound({ q: at, files: [] }), // no list is no harm: "@" stays text
      );
    }, 120);
    return () => {
      current = false;
      clearTimeout(wait);
    };
  }, [at, findFiles]);
  const options = (t: string) =>
    findFiles && atWord(t) !== null ? fileChoices(t, found) : suggest(t, sources);

  // biome-ignore lint/correctness/useExhaustiveDependencies: options reads found and sources
  const suggestions = useMemo(() => options(text), [text, sources, found]);
  // The line under the input: the keys that send and make a new line. The model and account are
  // in the status bar below it, said once.
  const { width } = useTerminalDimensions();
  const keys = kitty ? HINT_KITTY : HINT_PLAIN;
  // A narrow terminal: no half a hint.
  const hint =
    (working ? HINTS_WORKING : [keys]).find(
      (h) => h.length <= (working ? (columns ?? width) - 4 : width - 8),
    ) ?? "";
  const popup = focused && suggestions.length > 0 && dismissed !== text;
  const choice = suggestions[Math.min(selected, suggestions.length - 1)];

  const replace = (value: string) => {
    const input = area.current;
    if (!input) return;
    input.setText(value);
    input.gotoBufferEnd();
    setText(value);
  };

  useEffect(() => {
    if (!typed) return;
    const read = () => draftText(readDraft(area.current, undefined, false));
    typed.current = read;
    return () => {
      if (typed.current === read) typed.current = null;
    };
  }, [typed]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once per text given back
  useEffect(() => {
    const input = area.current;
    if (!restore || !input) return;
    input.insertText(restore.text);
    setText(input.plainText);
    onRestored?.();
  }, [restore]);

  const send = (raw: string, later = false) => {
    if (!onSubmit(readDraft(area.current, raw), later)) return;
    recall.current = null;
    replace("");
  };

  /** An image becomes a tag at the cursor once the gateway has kept it. */
  const attach = async (keep: () => Promise<Attachment["image"] | null>, what: string) => {
    try {
      const image = await keep();
      if (!image) return onNotice?.("The clipboard has no image to paste.");
      const input = area.current;
      if (!input) return;
      const tag = nextTag(imageChips(input));
      insertMark(input, { kind: "image", tag, image }, " ");
      setText(input.plainText);
    } catch (e: unknown) {
      const why = e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : String(e);
      onNotice?.(`Couldn't attach ${what}: ${why}`, true);
    }
  };

  /** A document is named at the cursor once the gateway has saved it: "Attached: …". */
  const attachDocument = async (keep: () => Promise<DeliveredFile>, what: string) => {
    try {
      const file = await keep();
      const input = area.current;
      if (!input) return;
      input.insertText(`Attached: ${file.path} `);
      setText(input.plainText);
    } catch (e: unknown) {
      const why = e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : String(e);
      onNotice?.(`Couldn't attach ${what}: ${why}`, true);
    }
  };

  const choose = (s: Suggestion) => {
    if (s.complete) return send(s.value);
    const input = area.current;
    if (s.file && input) {
      const at = s.value.length - s.file.length - 2;
      input.setSelection(
        input.editBuffer.stringIndexToCellOffset(at),
        input.editBuffer.stringIndexToCellOffset(input.plainText.length),
      );
      insertMark(input, { kind: "file", path: s.file }, " ");
      setText(input.plainText);
    } else replace(s.value);
    setSelected(0);
  };

  /** A waiting message comes back to edit, as it was written, before what was typed meanwhile. */
  const edit = async (id: string) => {
    waiting?.pick(null);
    const back = await waiting?.edit(id);
    const input = area.current;
    if (!input) return;
    if (!back) return onNotice?.("Enzo has that message already.");
    const now = readDraft(input, undefined, false);
    restoreDraft(input, now.text.trim() ? [back, now] : [back]);
    setText(input.plainText);
  };

  /** The keys that pick a waiting message and act on it, in an empty input. True: used. */
  const onLine = (key: KeyEvent): boolean => {
    if (!waiting || waiting.items.length === 0 || key.ctrl || key.meta) return false;
    const ids = waiting.items.map((i) => i.id);
    const at = waiting.picked === null ? -1 : ids.indexOf(waiting.picked);
    const id = ids[at];
    if (key.name === "up" || key.name === "down") {
      const by = key.name === "up" ? -1 : 1;
      if (id === undefined) {
        if (by > 0 || key.shift) return false;
        waiting.pick(ids.at(-1) ?? null);
      } else if (key.shift) waiting.move(id, by);
      else waiting.pick(by < 0 ? (ids[at - 1] ?? id) : (ids[at + 1] ?? null));
      return true;
    }
    if (id === undefined || key.shift) return false;
    if (key.name === "return" || key.name === "kpenter") {
      void edit(id);
      return true;
    }
    // A Mac's delete key says "backspace".
    if (key.name === "delete" || key.name === "backspace") {
      waiting.pick(ids[at + 1] ?? ids[at - 1] ?? null);
      waiting.remove(id);
      return true;
    }
    return false;
  };

  useKeyboard((key) => {
    if (!focused || key.defaultPrevented) return;
    const plain = !key.ctrl && !key.meta && !key.shift;
    // Keys can arrive faster than the screen redraws (fast typing, a paste, a macro): go by what
    // the input holds now, not by what was last drawn, or Enter runs a stale choice (#56).
    const typed = area.current?.plainText ?? text;
    const drawn = typed === text;
    const shown = drawn ? suggestions : options(typed);
    const open = focused && shown.length > 0 && dismissed !== typed;
    const picked = drawn ? choice : shown[0];
    if (key.ctrl && key.name === "v" && images) {
      // Ctrl+V pastes an image from the clipboard (Cmd+V pastes text in most terminals).
      key.preventDefault();
      void attach(() => images.clipboard(), "the clipboard's image");
      return;
    }
    if (key.ctrl && key.name === "c" && typed) {
      // Ctrl+C clears what was typed; on an empty input it quits (the app handles that).
      key.preventDefault();
      recall.current = null;
      return replace("");
    }
    if (key.ctrl && key.name === "s") {
      // Send it when Enzo is done, not into the job that runs (ADR 0117).
      key.preventDefault();
      return send(typed, true);
    }
    if (typed === "" && recall.current === null && onLine(key)) return key.preventDefault();
    if (open && picked) {
      if (key.name === "up" || key.name === "down") {
        key.preventDefault();
        const step = key.name === "up" ? -1 : 1;
        return setSelected((i) => (i + step + shown.length) % shown.length);
      }
      if (key.name === "tab") {
        key.preventDefault();
        return choose({ ...picked, complete: false });
      }
      if ((key.name === "return" || key.name === "kpenter") && plain) {
        key.preventDefault();
        // A whole command name typed out runs as typed: "/model" opens the model picker.
        // With a space after it, an argument is being chosen from the list instead.
        if (COMMAND_LIST.some((c) => c.name === typed)) return send(typed);
        return choose(picked);
      }
      if (key.name === "escape") {
        key.preventDefault();
        return setDismissed(typed);
      }
    }
    if ((key.name === "return" || key.name === "kpenter") && plain && typed.endsWith("\\")) {
      // A backslash before Enter makes a new line, in any terminal (#58). Only one at the very
      // end counts, as in Claude Code: "C:\\" mid-text is just text.
      key.preventDefault();
      const input = area.current;
      if (!input) return;
      input.gotoBufferEnd();
      input.deleteCharBackward();
      input.newLine();
      return setText(input.plainText);
    }
    if (!plain || (key.name !== "up" && key.name !== "down") || open) return;
    // Up and Down bring back earlier messages, when the input is empty or shows one of them.
    const back = recall.current;
    if (back === null && (typed !== "" || key.name === "down")) return;
    if (back !== null && typed !== history[back.at]) return; // edited: arrows move the cursor
    key.preventDefault();
    if (key.name === "up") {
      const at = back === null ? history.length - 1 : back.at - 1;
      if (at < 0) return;
      recall.current = { at, draft: back?.draft ?? typed };
      return replace(history[at] ?? "");
    }
    if (back === null) return;
    const at = back.at + 1;
    if (at >= history.length) {
      recall.current = null;
      return replace(back.draft);
    }
    recall.current = { at, draft: back.draft };
    replace(history[at] ?? "");
  });

  usePaste((event) => {
    if (!focused || !area.current) return;
    // Pasted line breaks never send the message, and a long paste shows as one short tag.
    event.preventDefault();
    const pasted = normalize(stripAnsiSequences(decodePasteBytes(event.bytes)));
    // A document dragged onto the terminal is saved in the Enzo folder and named in the
    // message, for Enzo to read (ADR 0042).
    const docs = images?.document ? documentPaths(pasted) : null;
    if (images?.document && docs) {
      const keep = images.document;
      for (const path of docs) void attachDocument(() => keep(path), path.split("/").pop() ?? path);
      return;
    }
    // A file dragged onto the terminal arrives as its path: an image file is attached (#53).
    const paths = images ? imagePaths(pasted) : null;
    if (images && paths) {
      for (const path of paths) void attach(() => images.file(path), path.split("/").pop() ?? path);
      return;
    }
    if (images && pasted.trim() === "") {
      // Some terminals paste nothing when the clipboard holds only an image: read it instead.
      void attach(() => images.clipboard(), "the clipboard's image");
      return;
    }
    if (shouldCollapse(pasted)) {
      const tag = tagFor(pasted, readDraft(area.current).pastes);
      insertMark(area.current, { kind: "paste", tag, text: pasted });
    } else {
      area.current.insertText(pasted);
    }
    setText(area.current.plainText);
  });

  const chips = imageChips(area.current);
  return (
    <box flexDirection="column" flexShrink={0}>
      {popup ? (
        <Popup suggestions={suggestions} selected={Math.min(selected, suggestions.length - 1)} />
      ) : null}
      {chips.length > 0 ? (
        <box flexDirection="column" paddingLeft={2} flexShrink={0}>
          <text fg={COLOR.accent} wrapMode="none">
            {clipped(`▣ ${chips.map(chipText).join("  ")}`, Math.max(10, width - 4))}
          </text>
          {canSee ? null : <text fg={COLOR.error}>{CANT_SEE}</text>}
        </box>
      ) : null}
      <box
        border
        borderStyle="rounded"
        borderColor={focused ? COLOR.accent : COLOR.faint}
        paddingLeft={1}
        paddingRight={1}
        flexDirection="row"
        flexShrink={0}
      >
        <text fg={focused ? COLOR.accent : COLOR.faint}>❯ </text>
        <textarea
          ref={area}
          focused={focused}
          flexGrow={1}
          placeholder={placeholder}
          placeholderColor={COLOR.faint}
          keyBindings={PROMPT_KEYS}
          minHeight={1}
          maxHeight={8}
          onContentChange={() => {
            setText(area.current?.plainText ?? "");
            if (area.current?.plainText) waiting?.pick(null); // typing: the keys are the box's
            setSelected(0);
          }}
          onSubmit={() => send(area.current?.plainText ?? "")}
        />
      </box>
      <box
        flexDirection="row"
        justifyContent={working ? "flex-start" : "flex-end"}
        paddingLeft={working ? 1 : 2}
        paddingRight={1}
      >
        <text fg={COLOR.faint} wrapMode="none">
          {hint || " "}
        </text>
      </box>
    </box>
  );
}

function imageChips(input: TextareaRenderable | null): Attachment[] {
  return readDraft(input).images.flatMap(({ image, placeholder }) =>
    placeholder ? [{ image, tag: placeholder.tag }] : [],
  );
}

function Popup({ suggestions, selected }: { suggestions: Suggestion[]; selected: number }) {
  const start = Math.max(0, Math.min(selected - POPUP_ROWS + 1, suggestions.length - POPUP_ROWS));
  const shown = suggestions.slice(start, start + POPUP_ROWS);
  const width = Math.min(30, Math.max(...shown.map((s) => s.label.length)) + 2);
  return (
    <box
      border
      borderStyle="rounded"
      borderColor={COLOR.faint}
      flexDirection="column"
      flexShrink={0}
      {...(suggestions.length > POPUP_ROWS
        ? { title: ` ${selected + 1}/${suggestions.length} ` }
        : {})}
      titleAlignment="right"
    >
      {shown.map((s, i) => {
        const on = start + i === selected;
        return (
          <box
            key={s.value}
            flexDirection="row"
            {...bg(on ? COLOR.selectedBg : undefined)}
            paddingLeft={1}
            flexShrink={0}
          >
            <box width={width} flexShrink={0} overflow="hidden" paddingRight={1}>
              <text fg={on ? COLOR.selectedFg : COLOR.accent} wrapMode="none">
                {s.label}
              </text>
            </box>
            <box flexGrow={1} flexShrink={1}>
              <text fg={on ? COLOR.selectedFg : COLOR.dim} wrapMode="none">
                {s.description}
              </text>
            </box>
          </box>
        );
      })}
      <box paddingLeft={1}>
        <text fg={COLOR.faint}>
          {suggestions[0]?.file
            ? "↑↓ choose · tab or enter add · esc close"
            : "↑↓ choose · tab complete · enter run · esc close"}
        </text>
      </box>
    </box>
  );
}

/** Whether the terminal reports keys with the kitty protocol (known once it has answered). */
function useKittyKeyboard(renderer: ReturnType<typeof useRenderer>): boolean {
  const [kitty, setKitty] = useState(renderer.capabilities?.kitty_keyboard === true);
  useEffect(() => {
    const update = () => setKitty(renderer.capabilities?.kitty_keyboard === true);
    renderer.on("capabilities", update);
    return () => {
      renderer.off("capabilities", update);
    };
  }, [renderer]);
  return kitty;
}
