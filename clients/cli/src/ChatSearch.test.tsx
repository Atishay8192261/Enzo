import { describe, expect, it, mock } from "bun:test";
import { CONVERSATION, enter, fakeClient, press, screen, settle, until } from "./testing.tsx";

const FOUND = {
  by_meaning: true,
  results: [
    {
      id: "c-bike",
      title: "Bike lock",
      when: new Date(Date.now() - 3 * 86_400_000).toISOString(),
      line: "Enzo: Your lock code is 4417.",
    },
    {
      id: "c-gym",
      title: null,
      when: new Date().toISOString(),
      line: "You: is the gym lock the same?",
    },
  ],
};

describe("/chats <words> (EZ-10)", () => {
  it("lists the chats that match with the line that matched, and opens the one picked", async () => {
    const searchConversations = mock(async (_q: string) => FOUND);
    const conversation = mock(async (id: string) => ({ ...CONVERSATION, id, title: "Bike lock" }));
    const messages = async () => [
      { role: "user" as const, parts: [{ type: "text" as const, text: "What is my lock code?" }] },
      { role: "assistant" as const, parts: [{ type: "text" as const, text: "It is 4417." }] },
    ];
    await using s = await screen(fakeClient({ searchConversations, conversation, messages }), {
      width: 100,
    });
    await enter(s, "/chats lock  code");
    const text = await until(s, "Chats that match");
    expect(searchConversations).toHaveBeenCalledWith("lock code");
    const picker = text.slice(text.indexOf("Chats that match"));
    expect(picker.indexOf("Bike lock")).toBeLessThan(picker.indexOf("Untitled chat"));
    expect(picker).toContain("Enzo: Your lock code is 4417.");
    expect(picker).toContain("You: is the gym lock the same?");
    await press(s, "RETURN");
    await until(s, "It is 4417.");
    expect(conversation).toHaveBeenCalledWith("c-bike");
    await settle(s);
  });

  it("says when nothing matches, and when it searched by words only", async () => {
    const searchConversations = mock(async (q: string) => ({
      results: [],
      by_meaning: q !== "ferry",
    }));
    await using s = await screen(fakeClient({ searchConversations }));
    await enter(s, "/chats lisbon");
    await until(s, "No chat matches “lisbon”. /chats lists them all.");
    await enter(s, "/chats ferry");
    await until(s, "searched by words only");
  });

  it("opens the full list without words", async () => {
    const searchConversations = mock(async () => FOUND);
    await using s = await screen(fakeClient({ searchConversations }));
    await enter(s, "/chats");
    await until(s, "Your chats");
    expect(searchConversations).not.toHaveBeenCalled();
  });
});
