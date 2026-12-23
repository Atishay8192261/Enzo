import { useState } from "react";
import type { SkyLook } from "./appearance.ts";

const LOOKS: readonly SkyLook[] = ["dawn", "day", "sunset", "night"];

/** The sky behind every screen: four gradients, the current one shown, cross-fading when it
 * changes (App.css), each with its own drifting clouds.
 *
 * `band`: the same sky again, cut to a strip across the top and drawn over the page on a phone,
 * fading out downwards. What scrolls under Search, the capsule and ••• fades into the sky instead
 * of showing through as a blurred smudge. The clouds start from the page's clock, so the strip's
 * clouds sit exactly over the ones behind. */
export function Sky({ look, band = false }: { look: SkyLook; band?: boolean }) {
  const [since] = useState(() =>
    typeof performance === "undefined" ? 0 : performance.now() / 1000,
  );
  return (
    <div className={band ? "sky band" : "sky"} aria-hidden="true">
      {LOOKS.map((l) => (
        <div key={l} className={`sky-look ${l}`} data-on={l === look}>
          <div className="sky-clouds" style={{ animationDelay: `-${since.toFixed(3)}s` }} />
        </div>
      ))}
    </div>
  );
}
