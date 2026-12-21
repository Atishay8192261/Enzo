import { describe, expect, it, mock } from "bun:test";
import type { AgentEvent, PersonaEdit } from "@enzo/sdk";
import { done, enter, events, fakeClient, personaOf, screen, until } from "./testing.tsx";

const card: AgentEvent = {
  type: "approval_needed",
  id: "appr_1",
  tool: "send_email",
  summary: "Send this email to Bob: hi",
  detail: null,
  arguments: { to: "bob" },
  privacy: [],
  session: null,
  always_asks: null,
};

describe("/persona (ADR 0081)", () => {
  it("shows the name and the character, the one in use marked", async () => {
    const persona = mock(async () => personaOf("Enzo", "aide"));
    await using s = await screen(fakeClient({ persona }));
    await enter(s, "/persona");
    const frame = await until(s, "Rename: /persona name <name>");
    expect(frame).toContain("(•‿•) Enzo");
    expect(frame).toContain("● Aide (/persona aide): Calm and polished, like a chief of staff.");
    expect(frame).toContain("○ Friend (/persona friend)");
    expect(frame).not.toContain("runs on Enzo"); // it is Enzo
  });

  it("picks a preset, keeping the name", async () => {
    const persona = mock(async () => personaOf("Jarvis", "friend"));
    const choosePersona = mock(async (edit: PersonaEdit) => personaOf("Jarvis", edit.preset));
    await using s = await screen(fakeClient({ persona, choosePersona }));
    await enter(s, "/persona playful");
    await until(s, "Playful: More wit and personality; the answer still comes first.");
    expect(choosePersona).toHaveBeenCalledWith({ preset: "playful" }); // the name stays
  });

  it("renames Enzo, keeping the preset: the header and each reply use the new name", async () => {
    const persona = mock(async () => personaOf("Enzo", "aide"));
    const choosePersona = mock(async (edit: PersonaEdit) =>
      personaOf(edit.name?.trim() || "Enzo", "aide"),
    );
    const client = fakeClient({
      persona,
      choosePersona,
      send: () => events(done({ text: "At your service." })),
    });
    await using s = await screen(client);
    await enter(s, "/persona name Mr. Jones");
    await until(s, "From your next message, Enzo goes by Mr. Jones.");
    expect(choosePersona).toHaveBeenCalledWith({ name: "Mr. Jones" }); // the preset stays
    await enter(s, "hello");
    const frame = await until(s, "At your service.");
    expect(frame).toContain("(•‿•) MR. JONES  │");
    expect(frame).toContain("◆ mr. jones");
    await enter(s, "/persona name");
    await until(s, "Back to Enzo, from your next message.");
    expect(choosePersona).toHaveBeenLastCalledWith({ name: "" });
    await until(s, "(•‿•) ENZO  │");
  });

  it("reads the name the gateway has when the chat opens", async () => {
    const client = fakeClient({
      persona: mock(async () => personaOf("Jarvis")),
      send: () => events(done({ text: "Hi." })),
    });
    await using s = await screen(client);
    await enter(s, "hello");
    const frame = await until(s, "Hi.");
    expect(frame).toContain("JARVIS");
    expect(frame).toContain("◆ jarvis");
  });

  it("edit opens the words' file; a preset it doesn't know shows the usage", async () => {
    const openPersona = mock(async () => ({
      location: "~/.config/enzo/persona.md",
      opened: false,
    }));
    const choosePersona = mock(async () => personaOf());
    await using s = await screen(fakeClient({ openPersona, choosePersona }));
    await enter(s, "/persona edit");
    await until(s, "Then pick it with /persona own.");
    expect(openPersona).toHaveBeenCalledTimes(1);
    await enter(s, "/persona grumpy");
    await until(s, "Usage: /persona [friend | aide | playful | plain | own | name <name> | edit]");
    expect(choosePersona).not.toHaveBeenCalled();
  });

  it("shows the user's own words and why a part is not used", async () => {
    const persona = mock(async () => ({
      ...personaOf("Enzo", "own", "Talk like a ship's cook."),
      problem: "Your own words are empty, so the friend speaks",
    }));
    await using s = await screen(fakeClient({ persona }));
    await enter(s, "/persona");
    const frame = await until(s, "Talk like a ship's cook.");
    expect(frame).toContain("Not used: Your own words are empty, so the friend speaks.");
  });
});

describe("the face (ADR 0081, #87)", () => {
  it("waits with the user while a card is open, and is idle again after", async () => {
    const client = fakeClient({
      send: () => events(card, done({ stop: "approval_pending", text: "Wait" })),
      resume: () => events(done({ text: "Sent." })),
    });
    await using s = await screen(client, { height: 40 });
    await enter(s, "email bob");
    const waiting = await until(s, "Approve this action?");
    expect(waiting).toContain("(°o°) ENZO is waiting for you");
    await enter(s, "y");
    const after = await until(s, "Sent.");
    expect(after).toContain("(•‿•) ENZO  │");
    expect(after).not.toContain("is waiting for you");
  });
});
