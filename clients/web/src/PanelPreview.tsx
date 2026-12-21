import type { GatewayClient, Panel, PanelBlock } from "@enzo/sdk";
import { useEffect, useState } from "react";
import { PanelCard } from "./Panel.tsx";

export type PreviewClient = Pick<GatewayClient, "messages" | "addPanel">;

/** What `make_panel` returned (server `panels/tools.py: Preview`). */
interface Made {
  id: number;
  state: string;
  reason: string | null;
  title: string;
  refreshes: string;
  blocks: PanelBlock[];
  /** The user's yes names it. Never drawn. */
  token: string;
}

/** A tool result for outside content is fenced: its own words are between the two markers. */
function unfenced(content: string): string {
  const m =
    /^<untrusted-data source="[^"]*" id="([0-9a-f]+)">\n([\s\S]*)\n<\/untrusted-data id="\1">$/.exec(
      content.trim(),
    );
  return m?.[2] ?? content;
}

/** The preview a stored `make_panel` result holds, or null when it is not one. */
export function readPreview(content: string | undefined): Made | null {
  if (!content) return null;
  try {
    const v = JSON.parse(unfenced(content)) as Record<string, unknown>;
    if (
      typeof v.panel !== "number" ||
      typeof v.token !== "string" ||
      typeof v.title !== "string" ||
      typeof v.state !== "string" ||
      !Array.isArray(v.blocks)
    )
      return null;
    return {
      id: v.panel,
      state: v.state,
      reason: typeof v.reason === "string" ? v.reason : null,
      title: v.title,
      refreshes: typeof v.refreshes === "string" ? v.refreshes : "",
      blocks: v.blocks as PanelBlock[],
      token: v.token,
    };
  } catch {
    return null;
  }
}

/** "every day" as the card says it: "Refreshes daily". */
export function refreshWords(refreshes: string): string {
  const said =
    {
      "every hour": "hourly",
      "every day": "daily",
      "every weekday": "on weekdays",
      "every week": "weekly",
    }[refreshes] ?? refreshes;
  return said ? `Refreshes ${said}` : "";
}

/**
 * The card a `make_panel` step leaves in the chat (ADR 0101 #6): the panel as it would look, how
 * often it refreshes, and `Add to Home`. Only that click adds it, with the preview's own token.
 * The result is read from the chat's stored messages, where it was kept; `again` changes when
 * the turn that made it has been stored.
 */
export function PanelPreview({
  client,
  chat,
  callId,
  again,
  onAdded,
}: {
  client: PreviewClient;
  chat: string | null;
  callId: string;
  again: unknown;
  /** Home reads itself again. */
  onAdded: () => void;
}) {
  const [made, setMade] = useState<Made | null>(null);
  const [step, setStep] = useState<"idle" | "adding" | "added">("idle");
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `again` is the reload signal
  useEffect(() => {
    if (!chat || made) return;
    let live = true;
    client.messages(chat).then(
      (all) => {
        if (!live) return;
        for (const m of all)
          for (const p of m.parts)
            if (p.type === "tool_result" && p.call_id === callId) setMade(readPreview(p.content));
      },
      () => {},
    );
    return () => {
      live = false;
    };
  }, [client, chat, callId, again, made]);

  if (!made) return null;
  const failed = made.state === "failed";
  const panel: Panel = {
    key: String(made.id),
    builtin: false,
    title: made.title,
    icon: "",
    blocks: made.blocks,
    refreshed_at: null,
    state: "preview",
    reason: null,
    every: null,
    chat_id: null,
    refreshing: false,
    hidden: false,
  };
  const add = async () => {
    setStep("adding");
    setError(null);
    try {
      await client.addPanel(made.id, made.token);
      setStep("added");
      onAdded();
    } catch (e: unknown) {
      setStep("idle");
      setError(
        `Couldn't add it: ${e instanceof Error ? e.message.replace(/^.*?HTTP \d+: /, "") : e}`,
      );
    }
  };
  return (
    <div className="panel-preview-card">
      <PanelCard
        panel={panel}
        preview
        empty={
          failed ? (
            <p className="pb pb-failed">Could not make it: {made.reason ?? "no reason given"}</p>
          ) : undefined
        }
      >
        {!failed && (
          <div className="preview-foot">
            <span>{refreshWords(made.refreshes)}</span>
            {step === "added" ? (
              <span role="status" className="added">
                <span aria-hidden="true">✓ </span>Added
              </span>
            ) : (
              <button
                type="button"
                className="keycap"
                disabled={step === "adding"}
                onClick={() => void add()}
              >
                Add to Home
              </button>
            )}
          </div>
        )}
        {error && (
          <p className="pb pb-failed" role="alert">
            {error}
          </p>
        )}
      </PanelCard>
    </div>
  );
}
