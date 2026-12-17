import { describe, expect, it } from "vitest";
import {
  atWord,
  chooseFile,
  editReferences,
  pickedPaths,
  referenced,
  withReferences,
} from "./refs.ts";
import { queuedText } from "./useChat.ts";

describe("@ file references (ADR 0076)", () => {
  it("reads only an @ that starts the last word", () => {
    expect(atWord("@")).toBe("");
    expect(atWord("sum up @pl")).toBe("pl");
    expect(atWord("sum up\n@Documents/pl")).toBe("Documents/pl");
    expect(atWord("mail ada@example.com")).toBeNull();
    expect(atWord("@plan.md done")).toBeNull();
    expect(atWord("no at here")).toBeNull();
  });

  it("puts the chosen file where the @ words were", () => {
    expect(chooseFile("sum up @pl", "Documents/plan.docx")).toBe("sum up @Documents/plan.docx ");
    expect(chooseFile("@", "notes/a.md")).toBe("@notes/a.md ");
    expect(chooseFile("nothing typed", "notes/a.md")).toBe("nothing typed");
  });

  it("attaches only chosen files the message still names", () => {
    const chosen = ["Documents/plan.docx", "notes/a.md", "notes/gone.md"];
    const text = "compare @Documents/plan.docx with @notes/a.md, and @notes/other.md";
    expect(referenced(text, chosen)).toEqual(["Documents/plan.docx", "notes/a.md"]);
    expect(withReferences(text, chosen)).toBe(
      `${text}\n\nAttached: Documents/plan.docx, notes/a.md`,
    );
    // A typed name that was never chosen is left as typed, and nothing is attached.
    expect(withReferences("read @notes/other.md", chosen)).toBe("read @notes/other.md");
    // A longer name is not the chosen one, and neither is a mail address.
    expect(referenced("@notes/a.mdx and x@notes/a.md", chosen)).toEqual([]);
    // Stops after the name end the sentence; a longer name is another file (Devin, #154).
    expect(referenced("see @notes/a.md, please", chosen)).toEqual(["notes/a.md"]);
    expect(referenced("is it @notes/a.md?!", chosen)).toEqual(["notes/a.md"]);
    expect(referenced("use @notes/a.md.bak instead", chosen)).toEqual([]);
    expect(referenced("@notes/a.md.", chosen)).toEqual(["notes/a.md"]);
    expect(referenced("She said “read @notes/a.md.” then left", chosen)).toEqual(["notes/a.md"]);
    expect(referenced("'see @notes/a.md'", chosen)).toEqual(["notes/a.md"]);
    // Named twice, attached once.
    expect(withReferences("@notes/a.md then @notes/a.md", chosen)).toBe(
      "@notes/a.md then @notes/a.md\n\nAttached: notes/a.md",
    );
  });

  it("prefers the longest valid chosen path at each mention without dropping separate mentions", () => {
    const chosen = ["Documents/plan.md", "Documents/plan.md review.md"];
    expect(referenced("read @Documents/plan.md review.md", chosen)).toEqual([
      "Documents/plan.md review.md",
    ]);
    expect(withReferences("read @Documents/plan.md review.md", chosen)).toBe(
      "read @Documents/plan.md review.md\n\nAttached: Documents/plan.md review.md",
    );
    expect(
      referenced("compare @Documents/plan.md and @Documents/plan.md review.md", chosen),
    ).toEqual(["Documents/plan.md", "Documents/plan.md review.md"]);
    expect(
      referenced("compare @Documents/plan.md review.md and @Documents/plan.md", chosen),
    ).toEqual(["Documents/plan.md", "Documents/plan.md review.md"]);
  });

  it("checks a mention against the expanded text beside a collapsed paste", () => {
    const tag = "[Pasted 3 lines]";
    const path = "plan.md";
    expect(
      queuedText([
        {
          text: `${tag}@${path}`,
          pastes: [{ at: 0, tag, text: "Intro\nSummary\n" }],
          chosen: [{ at: tag.length, path }],
          images: [],
        },
      ]),
    ).toBe("Intro\nSummary\n@plan.md\n\nAttached: plan.md");
  });

  it("uses the edit caret to distinguish two identical mentions", () => {
    const path = "notes/a.md";
    const mention = `@${path}`;
    const before = `${mention}\n\n${mention}`;
    const chosen = [{ at: 0, path }];
    expect(pickedPaths(mention, editReferences(before, mention, chosen, 0))).toEqual([]);
    expect(pickedPaths(mention, editReferences(before, mention, chosen, mention.length))).toEqual([
      path,
    ]);
  });
});
