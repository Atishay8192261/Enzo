import { describe, expect, it, mock } from "bun:test";
import type { StoredMessage } from "@enzo/sdk";
import {
  arrow,
  CONVERSATION,
  enter,
  fakeClient,
  memory,
  press,
  screen,
  settle,
  until,
} from "./testing.tsx";

const TRIP: StoredMessage[] = [
  { role: "user", parts: [{ type: "text", text: "Plan a trip to Lisbon" }] },
  { role: "assistant", parts: [{ type: "text", text: "Three days: Alfama first." }] },
  { role: "user", parts: [{ type: "text", text: "Make it cheaper" }] },
  { role: "assistant", parts: [{ type: "text", text: "Hostels, and the 28 tram." }] },
];

describe("/fork (EZ-13)", () => {
  it("picks a message, copies the chat up to its reply, and opens the copy", async () => {
    const messages = mock(async (id: string) => (id === "c-trip" ? TRIP : TRIP.slice(0, 2)));
    const conversation = mock(async (id: string) => ({
      ...CONVERSATION,
      id,
      title: id === "forked" ? "Plan a trip to Lisbon (fork)" : "Plan a trip to Lisbon",
    }));
    const forkConversation = mock(async (_id: string, _turns?: number) => ({
      id: "forked",
      title: "Plan a trip to Lisbon (fork)",
    }));
    await using s = await screen(fakeClient({ messages, conversation, forkConversation }), {
      memory: memory("c-trip"),
      start: "last",
      width: 100,
      ready: "Hostels, and the 28 tram.",
    });

    await enter(s, "/fork");
    const screenText = await until(s, "Fork from which message?");
    const picker = screenText.slice(screenText.indexOf("Fork from which message?"));
    // The newest first: forking from it copies the whole chat.
    expect(picker.indexOf("Make it cheaper")).toBeLessThan(picker.indexOf("Plan a trip to Lisbon"));
    expect(picker).toContain("the whole chat");
    await arrow(s, "down");
    await press(s, "RETURN");
    await until(s, "You're in the fork now: “Plan a trip to Lisbon (fork)”");
    expect(forkConversation).toHaveBeenCalledWith("c-trip", 1);
    expect(conversation).toHaveBeenCalledWith("forked");
    await settle(s);
  });

  it("says why when there is nothing to fork, and refuses a bad point", async () => {
    const forkConversation = mock(async () => ({ id: "forked", title: "x" }));
    await using s = await screen(fakeClient({ forkConversation }));
    await enter(s, "/fork");
    await until(s, "Send a message first: there is nothing to fork yet.");
    expect(forkConversation).not.toHaveBeenCalled();
  });

  it("shows the gateway's words when Enzo is still working", async () => {
    const forkConversation = mock(async () => {
      throw new Error("HTTP 409: Enzo is still working in this chat. Stop it, or wait.");
    });
    await using s = await screen(fakeClient({ messages: async () => TRIP, forkConversation }), {
      memory: memory("c-trip"),
      start: "last",
      ready: "Hostels, and the 28 tram.",
    });
    await enter(s, "/fork 0");
    await until(s, "Usage: /fork");
    await enter(s, "/fork 2");
    await until(s, "Enzo is still working in this chat. Stop it, or wait.");
  });
});
