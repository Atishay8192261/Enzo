import { usedLines, usedWords } from "@enzo/chat";
import type { Used as UsedThings } from "@enzo/sdk";

/**
 * What Enzo used for a reply (ADR 0084): one small line under it ("Used 3 memories, 1 past
 * chat") that opens to list each memory's words and each past chat's title.
 */
export function Used({ used }: { used: UsedThings }) {
  const words = usedWords(used);
  if (!words) return null;
  return (
    <details className="used">
      <summary>{words}</summary>
      <ul>
        {usedLines(used).map((line, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: a fixed list; two lines may read alike
          <li key={i}>{line}</li>
        ))}
      </ul>
    </details>
  );
}
