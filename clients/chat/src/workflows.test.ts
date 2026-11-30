import type { ConversationUsage, GatewayEvent, StoredMessage, WorkflowNotice } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import { eventText, initialState, reduce, toItems } from "./chat.ts";

const user = (text: string): StoredMessage => ({
  role: "user",
  parts: [
    { type: "text", text },
    { type: "text", text: "[sent …]" },
  ],
});
const reply = (text: string): StoredMessage => ({
  role: "assistant",
  parts: [{ type: "text", text }],
});

const notice = (
  after: number,
  kind: WorkflowNotice["kind"],
  text: string,
  result: string | null = null,
): WorkflowNotice => ({ run: 4, kind, text, result, after, at: "2026-11-30T10:00:00Z" });

const used = {
  input_tokens: 10,
  output_tokens: 2,
  cached_input_tokens: 0,
  calls: 1,
  cost_usd: 0.01,
  plan: false,
  models: ["m"],
  model_ms: 100,
  started_at: "2026-11-30T09:59:00Z",
};

describe("workflow runs in a chat (spec §9.6)", () => {
  it("shows each line where it arrived, and a finished run's result as a reply under it", () => {
    const messages = [user("Compare the kettles"), reply("Started it.")];
    const usage: ConversationUsage = { total: used, turns: [used] };
    const items = toItems(
      messages,
      usage,
      [],
      [],
      [
        notice(1, "started", "Started workflow “Compare products” (run #4): 3 steps."),
        notice(2, "done", "Workflow “Compare products” (run #4) finished.", "| A | $40 |"),
      ],
    );
    expect(items.map((i) => [i.role, i.text, i.by])).toEqual([
      ["user", "Compare the kettles", undefined],
      ["notice", "Started workflow “Compare products” (run #4): 3 steps.", undefined],
      ["assistant", "Started it.", undefined],
      ["notice", "Workflow “Compare products” (run #4) finished.", undefined],
      ["assistant", "| A | $40 |", "workflow run #4"],
    ]);
    // The turn's facts stay on its own reply, not on the run's result.
    expect(items[2]?.stats?.usage).toEqual(used);
    expect(items[4]?.stats).toBeUndefined();
    expect(items[4]?.run).toBe(4);
  });

  it("shows a run's news live, with its result under the line", () => {
    const open = { ...initialState, status: "ready" as const, conversationId: "c1" };
    const done = reduce(open, {
      type: "workflow",
      text: "Workflow “Compare products” (run #4) finished.",
      run: 4,
      result: "A wins.",
    });
    expect(done.items.map((i) => [i.role, i.text])).toEqual([
      ["notice", "Workflow “Compare products” (run #4) finished."],
      ["assistant", "A wins."],
    ]);
    const waits = reduce(open, { type: "workflow", text: "It waits.", run: 4, result: null });
    expect(waits.items.map((i) => i.role)).toEqual(["notice"]);
    const event: GatewayEvent = {
      kind: "workflow",
      run: 4,
      workflow: "compare-products",
      title: "Compare products",
      status: "waiting",
      words: "Workflow run #4 waits for your approval.",
      result: null,
      conversation_id: "c2",
    };
    expect(eventText(event)).toBe("Workflow run #4 waits for your approval.");
  });
});
