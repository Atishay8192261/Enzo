import { describe, expect, it, mock } from "bun:test";
import type { Conversation } from "@enzo/sdk";
import {
  CONVERSATION,
  done,
  enter,
  events,
  fakeClient,
  gone,
  memory,
  screen,
  settle,
  until,
} from "./testing.tsx";

const SIGN = "Temporary chat: Enzo won't remember it";

describe("temporary chats (EZ-09)", () => {
  it("/temp starts one: the sign shows, its first message makes it temporary, /keep keeps it", async () => {
    const createConversation = mock(
      async (_kind?: string, _title?: string, _brain?: string | null, _temporary?: boolean) => ({
        ...CONVERSATION,
        id: "t1",
        temporary: true,
      }),
    );
    const keepConversation = mock(async (_id: string) => {});
    const remembered = memory("before");
    await using s = await screen(
      fakeClient({
        createConversation,
        keepConversation,
        send: () =>
          events({ type: "text", text: "Noted, for now." }, done({ text: "Noted, for now." })),
      }),
      { memory: remembered, width: 140 },
    );

    await enter(s, "/temp");
    await until(s, SIGN);
    await enter(s, "a gift idea for Ana");
    await until(s, "Noted, for now.");
    expect(createConversation).toHaveBeenCalledWith("main", undefined, null, true);
    expect(remembered.get()).toBe("before"); // `enzo -c` never reopens a temporary chat

    await enter(s, "/keep");
    await until(s, "Kept: an ordinary chat now.");
    await gone(s, SIGN);
    expect(keepConversation).toHaveBeenCalledWith("t1");
    expect(remembered.get()).toBe("t1");
    await settle(s);
  });

  it("/keep in an ordinary chat says there is nothing to keep, and /new is ordinary", async () => {
    const keepConversation = mock(async (_id: string) => {});
    await using s = await screen(fakeClient({ keepConversation }), { width: 140 });
    await enter(s, "/temp");
    await until(s, SIGN);
    await enter(s, "/new");
    await gone(s, SIGN);
    await enter(s, "/keep");
    await until(s, "This chat is already kept: only a /temp chat needs /keep.");
    expect(keepConversation).not.toHaveBeenCalled();
  });

  it("a temporary chat opened again shows its sign", async () => {
    const temporary: Conversation = { ...CONVERSATION, id: "t1", temporary: true };
    await using s = await screen(fakeClient({ conversation: async () => temporary }), {
      memory: memory("t1"),
      start: "last",
      width: 140,
    });
    await until(s, SIGN);
  });
});
