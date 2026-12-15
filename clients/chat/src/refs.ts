/**
 * "@" file references (EZ-08, ADR 0076): typing "@pl" lists files to name; a chosen one rides
 * with the message as "Attached: <path>", the same line a dropped document gets.
 */

/** The words typed after an "@" that starts a word at the end of the input, or null:
 * "sum up @pl" gives "pl", "@" gives "", but "ada@example.com" and "@pl done" give null. */
export function atWord(text: string): string | null {
  const found = /(?:^|\s)@([^\s@]*)$/.exec(text);
  return found ? (found[1] ?? "") : null;
}

/** The input with the "@words" being typed replaced by the chosen file, ready for more words. */
export function chooseFile(text: string, path: string): string {
  const typed = atWord(text);
  if (typed === null) return text;
  return `${text.slice(0, text.length - typed.length)}${path} `;
}

/** The chosen files still named in the message: "@path", then the end, a space, or stops that
 * end the sentence or close a quote ("@plan.md, please", "read @plan.md.”"), never more of a longer name ("@plan.md.bak"). */
export function referenced(text: string, chosen: readonly string[]): string[] {
  const unique = [...new Set(chosen)];
  const byLength = [...unique].sort((a, b) => b.length - a.length);
  const matched = new Set<string>();
  for (let at = text.indexOf("@"); at >= 0; at = text.indexOf("@", at + 1)) {
    const before = at === 0 ? " " : text.charAt(at - 1);
    if (!/\s/.test(before)) continue;
    const hit = byLength.find((path) => {
      const named = `@${path}`;
      return (
        text.startsWith(named, at) && /^[.,;:!?)\]"'”’»]*(\s|$)/.test(text.slice(at + named.length))
      );
    });
    if (hit !== undefined) {
      matched.add(hit);
      at += hit.length;
    }
  }
  return unique.filter((path) => matched.has(path));
}

/** The message with each chosen file it names attached at its end: "Attached: a, b". A typed
 * "@name" that was never chosen from the list is left as typed. */
export function withReferences(text: string, chosen: readonly string[]): string {
  const files = referenced(text, chosen);
  if (files.length === 0) return text;
  return `${text.trimEnd()}\n\nAttached: ${files.join(", ")}`;
}
