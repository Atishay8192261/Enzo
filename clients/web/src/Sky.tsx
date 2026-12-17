import type { SkyLook } from "./appearance.ts";

const LOOKS: readonly SkyLook[] = ["dawn", "day", "sunset", "night"];

/** The sky behind every screen: four gradients, the current one shown, cross-fading when it
 * changes (App.css), each with its own drifting clouds. */
export function Sky({ look }: { look: SkyLook }) {
  return (
    <div className="sky" aria-hidden="true">
      {LOOKS.map((l) => (
        <div key={l} className={`sky-look ${l}`} data-on={l === look}>
          <div className="sky-clouds" />
        </div>
      ))}
    </div>
  );
}
