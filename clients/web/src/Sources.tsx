import { sourcesByService } from "@enzo/chat";
import type { Source } from "@enzo/sdk";
import { safeUrl } from "./Markdown.tsx";

/**
 * Where results Enzo never keeps came from, right under the reply (ADR 0080). Google Maps asks
 * for its name as written (never translated or broken across lines) and a link per source.
 */
export function Sources({ sources }: { sources: Source[] }) {
  return (
    <p className="sources">
      {sourcesByService(sources).map(([service, list]) => (
        <span key={service} className="sources-group">
          <span className="sources-service" translate="no">
            {service}
          </span>
          {": "}
          {list.map((s, i) => (
            <span key={s.url}>
              {i > 0 && " · "}
              <a href={safeUrl(s.url)} target="_blank" rel="noopener noreferrer">
                {s.title}
              </a>
            </span>
          ))}
        </span>
      ))}
    </p>
  );
}
