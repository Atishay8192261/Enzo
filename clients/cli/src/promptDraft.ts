import type { MessageDraft, Queued } from "@enzo/chat";
import type { TextareaRenderable } from "@opentui/core";
import { type Attachment, nextTag } from "./images.ts";
import { type Paste, tagFor } from "./paste.ts";

type Mark =
  | { kind: "file"; path: string }
  | ({ kind: "paste" } & Paste)
  | ({ kind: "image" } & Attachment);

const token = (mark: Mark) => (mark.kind === "file" ? `@${mark.path}` : mark.tag);

function markAt(input: TextareaRenderable, at: number, mark: Mark) {
  input.extmarks.create({
    start: input.editBuffer.stringIndexToCellOffset(at),
    end: input.editBuffer.stringIndexToCellOffset(at + token(mark).length),
    data: mark,
  });
}

export function insertMark(input: TextareaRenderable, mark: Mark, trailing = "") {
  const cell = input.getSelection()?.start ?? input.cursorOffset;
  const at = input.editBuffer.cellOffsetToStringIndex(cell);
  input.insertText(token(mark) + trailing);
  markAt(input, at, mark);
}

export function readDraft(
  input: TextareaRenderable | null,
  raw = input?.plainText ?? "",
  trim = true,
) {
  const text = trim ? raw.trim() : raw;
  const leading = trim ? raw.length - raw.trimStart().length : 0;
  const chosen: MessageDraft["chosen"][number][] = [];
  const pastes: NonNullable<MessageDraft["pastes"]>[number][] = [];
  const images: MessageDraft["images"][number][] = [];
  if (input) {
    for (const extmark of input.extmarks.getAll()) {
      const mark = extmark.data as Mark;
      const start = input.editBuffer.cellOffsetToStringIndex(extmark.start);
      const end = input.editBuffer.cellOffsetToStringIndex(extmark.end);
      const tag = token(mark);
      if (raw.slice(start, end) !== tag) continue;
      const at = start - leading;
      if (mark.kind === "file") chosen.push({ at, path: mark.path });
      else if (mark.kind === "paste") pastes.push({ at, tag, text: mark.text });
      else images.push({ image: mark.image, placeholder: { at, tag } });
    }
  }
  return { text, chosen, pastes, images };
}

export function restoreDraft(input: TextareaRenderable, waiting: Queued) {
  let text = "";
  const marks: { at: number; mark: Mark }[] = [];
  const pastes: Paste[] = [];
  const images: Attachment[] = [];
  for (const part of waiting) {
    if (!part.text) continue;
    if (text) text += "\n\n";
    const from: typeof marks = [
      ...part.chosen.map(({ at, path }) => ({ at, mark: { kind: "file" as const, path } })),
      ...(part.pastes ?? []).map(({ at, tag, text }) => ({
        at,
        mark: { kind: "paste" as const, tag, text },
      })),
    ];
    for (const { image, placeholder } of part.images) {
      if (placeholder) {
        from.push({
          at: placeholder.at,
          mark: { kind: "image", tag: placeholder.tag, image },
        });
      }
    }
    from.sort((a, b) => a.at - b.at);
    let end = 0;
    for (const { at, mark } of from) {
      text += part.text.slice(end, at);
      end = at + token(mark).length;
      if (mark.kind === "image") {
        mark.tag = nextTag(images);
        images.push(mark);
      } else if (mark.kind === "paste") {
        mark.tag = tagFor(mark.text, pastes);
        pastes.push(mark);
      }
      marks.push({ at: text.length, mark });
      text += token(mark);
    }
    text += part.text.slice(end);
  }
  input.setText(text);
  for (const { at, mark } of marks) markAt(input, at, mark);
  input.gotoBufferEnd();
}
