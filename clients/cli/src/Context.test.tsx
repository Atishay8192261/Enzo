import { describe, expect, it, mock } from "bun:test";
import type { ContextUse } from "@enzo/sdk";
import { contextReply } from "./commands.ts";
import { CONVERSATION, done, enter, events, fakeClient, screen, until } from "./testing.tsx";

const USE: ContextUse = {
  brain: "claude-sonnet",
  tokens: 61_200,
  percent: 38,
  compact_at: 160_000,
  limit: 180_000,
  instructions: 6_600,
  recalled: 1_400,
  chat: 41_200,
  summary: 12_000,
};

describe("how full a chat is (EZ-12)", () => {
  it("/context lists each part against the point where older messages are summarized", () => {
    expect(contextReply(USE)).toBe(
      [
        "Context: 61.2k of 160k tokens (38%) on claude-sonnet",
        "• Instructions and tools: 6,600",
        "• Memory and notes: 1,400",
        "• Chat so far: 41.2k",
        "• Summary of older messages: 12.0k",
        "From 100%, older messages are summarized before a reply, when that frees room.",
      ].join("\n"),
    );
    expect(contextReply({ ...USE, summary: 0 })).not.toContain("Summary of older messages");
  });

  it("the status bar shows the figure each reply brings, and /context asks for the parts", async () => {
    const context = mock(async () => ({ ...USE, percent: 41 }));
    const client = fakeClient({
      conversation: async () => CONVERSATION,
      context,
      send: () => events({ type: "text", text: "Done." }, done({ text: "Done.", context: USE })),
    });
    await using s = await screen(client, { start: "last", width: 120 });
    await until(s, "context 41%"); // opened: the chat's figure
    await enter(s, "hello");
    await until(s, "context 38%"); // after the reply: the figure it came with
    await enter(s, "/context");
    await until(s, "Memory and notes: 1,400");
    expect(context).toHaveBeenCalledWith(CONVERSATION.id);
  });

  it("says why there is nothing to show yet", async () => {
    await using fresh = await screen(fakeClient(), { width: 120 });
    await enter(fresh, "/context");
    await until(fresh, "this chat starts with your first message");
  });
});
