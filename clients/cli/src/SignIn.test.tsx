import { describe, expect, it, mock } from "bun:test";
import type { AgentEvent } from "@enzo/sdk";
import { siteName } from "./SignInPrompt.tsx";
import { done, enter, events, fakeClient, press, screen, settle, type, until } from "./testing.tsx";

const SECRET = "hunter2-secret";

function card(hint: string | null = "atie@example.com"): AgentEvent {
  return {
    type: "approval_needed",
    id: "appr_7",
    tool: "browser_ask_sign_in",
    summary: "Sign in to example.com",
    detail: null,
    arguments: { site: "https://www.example.com", seen: "e4" },
    privacy: [],
    session: null,
    always_asks: "signs in",
    login: { site: "https://www.example.com", username_hint: hint },
  };
}

function signInClient(hint: string | null = "atie@example.com") {
  const decide = mock(async () => {});
  const signInOnce = mock(async (_c: string, _a: string, _u: string, _p: string) => {});
  const client = fakeClient({
    decide,
    signInOnce,
    send: () => events(card(hint), done({ stop: "approval_pending", text: "Wait" })),
    resume: () => events(done({ text: "Signed in." })),
  });
  return { client, decide, signInOnce };
}

describe("a one-time sign-in card in the terminal (ADR 0093)", () => {
  it("says what it is, with no 'for this session' choice", async () => {
    const { client } = signInClient();
    await using s = await screen(client, { height: 40 });
    await enter(s, "log in to the shop");
    const shown = await until(s, "Sign in to example.com?");
    expect(shown).toContain("Enzo fills this in once on example.com, then forgets it.");
    expect(shown).toContain("y to sign in · n declines");
    expect(shown).toContain("y + enter to type your username and password (hidden)");
    expect(shown).not.toContain("approves for this session");
  });

  it("y asks for the username and a hidden password, sent once and never shown", async () => {
    const { client, decide, signInOnce } = signInClient();
    await using s = await screen(client, { height: 40 });
    await enter(s, "log in to the shop");
    await until(s, "Sign in to example.com?");
    await enter(s, "y");
    const asked = await until(s, "Username or email: atie@example.com");
    expect(asked).toContain("used once, never saved");
    expect(decide).not.toHaveBeenCalled(); // a bare yes is never sent for this card
    await press(s, "RETURN");
    await type(s, SECRET);
    await press(s, "p", { ctrl: true }); // the app's own keys wait while the password is typed
    const typing = await until(s, `${SECRET.length} characters`);
    expect(typing).not.toContain("Type to filter");
    expect(typing).not.toContain(SECRET);
    await press(s, "RETURN");
    const after = await until(s, "Signed in.");
    expect(signInOnce).toHaveBeenCalledWith("c1", "appr_7", "atie@example.com", SECRET);
    expect(decide).not.toHaveBeenCalled();
    expect(after).not.toContain(SECRET);
  });

  it("the username can be changed, and an empty password sends nothing", async () => {
    const { client, signInOnce } = signInClient(null);
    await using s = await screen(client, { height: 40 });
    await enter(s, "log in to the shop");
    await until(s, "Sign in to example.com?");
    await enter(s, "y");
    await until(s, "Username or email:");
    await type(s, "wrong");
    await press(s, "u", { ctrl: true });
    await type(s, "ada");
    await press(s, "TAB");
    await until(s, "› Password (hidden)");
    await press(s, "RETURN"); // no password yet
    await settle(s);
    expect(signInOnce).not.toHaveBeenCalled();
    await type(s, SECRET);
    await press(s, "RETURN");
    await until(s, "Signed in.");
    expect(signInOnce).toHaveBeenCalledWith("c1", "appr_7", "ada", SECRET);
  });

  it("Esc sends nothing and leaves the card open; n then declines", async () => {
    const { client, decide, signInOnce } = signInClient();
    await using s = await screen(client, { height: 40 });
    await enter(s, "log in to the shop");
    await until(s, "Sign in to example.com?");
    await enter(s, "y");
    await until(s, "Username or email:");
    await press(s, "RETURN");
    await type(s, SECRET);
    await press(s, "ESCAPE");
    const shown = await until(s, "Sign-in not sent. The card is still open");
    expect(shown).toContain("Sign in to example.com?");
    expect(signInOnce).not.toHaveBeenCalled();
    await enter(s, "n");
    await until(s, "Signed in."); // the fake resumes either way
    expect(decide).toHaveBeenCalledWith("c1", "appr_7", false, false);
    expect(signInOnce).not.toHaveBeenCalled();
  });
});

describe("siteName", () => {
  it("shows the host people read", () => {
    expect(siteName("https://www.example.com/login")).toBe("example.com");
    expect(siteName("shop.example")).toBe("shop.example");
    expect(siteName(null)).toBe("this site");
  });
});
