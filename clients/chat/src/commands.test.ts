import { expect, it } from "vitest";
import { withoutLogin } from "./commands.ts";

it.each([
  [
    "Google Calendar is not connected. Run `/login google` and I can check.",
    "Google Calendar is not connected. Press Connect Google and I can check.",
    "google",
  ],
  [
    "GitHub is not connected: run /login github",
    "GitHub is not connected: press Connect GitHub",
    "github",
  ],
  ["Sign in again: /login chatgpt", "Sign in again: Continue with ChatGPT", "chatgpt"],
  ["Connect it first: **/login google read**", "Connect it first: Connect Google", "google"],
  [
    "this sign-in expired: start again with /login google",
    "this sign-in expired: start again with Connect Google",
    "google",
  ],
  [
    "Voice notes need an OpenAI API key: connect one with /login openai",
    "Voice notes need an OpenAI API key: connect one in Settings, Accounts",
    "accounts",
  ],
  [
    "Use an API key instead: /login openai",
    "Use an API key instead: connect OpenAI in Settings, Accounts",
    "accounts",
  ],
  [
    "Connect a model account: /login openai, or /login chatgpt (your ChatGPT plan)",
    "Connect a model account: connect OpenAI in Settings, Accounts, or Continue with ChatGPT (your ChatGPT plan)",
    "chatgpt",
  ],
  [
    "Your saved GitHub token no longer works: /login github token",
    "Your saved GitHub token no longer works: connect GitHub in Settings, Accounts",
    "accounts",
  ],
])("%s", (said, shown, connect) => {
  expect(withoutLogin(said, "any")).toEqual({ text: shown, connect });
});

it("knows the button's own words, and a command with the odd space some models write", () => {
  const said = "Google is not connected: press Connect Google under this reply.";
  expect(withoutLogin(said, "google")).toEqual({ text: said, connect: "google" });
  expect(withoutLogin(said)).toEqual({ text: said, connect: "accounts" }); // a chat opened again
  expect(withoutLogin("Run `/login\u202fgoogle`.", "google").text).toBe("Press Connect Google.");
  expect(withoutLogin("Connect GitHub Actions to AWS.").connect).toBeUndefined();
});

it("signs in with one press only where Enzo itself says that the account is missing", () => {
  const said = "Your session ended. Run `/login google`.";
  expect(withoutLogin(said, "google").connect).toBe("google");
  for (const asks of [undefined, "github"] as const)
    expect(withoutLogin(said, asks)).toEqual({
      text: "Your session ended. Connect Google in Settings, Accounts.",
      connect: "accounts",
    });
});

it.each(["Your login works.", "See https://example.com/login google it", "The /loginx page"])(
  "leaves other words alone: %s",
  (said) => {
    expect(withoutLogin(said)).toEqual({ text: said });
  },
);
