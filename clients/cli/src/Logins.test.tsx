import { describe, expect, it, mock } from "bun:test";
import { GatewayError } from "@enzo/sdk";
import { enter, fakeClient, gone, paste, press, screen, type, until } from "./testing.tsx";

// Built at run time: nothing here is a real secret.
const PASSPHRASE = `pass-${"p".repeat(12)}`;
const PASSWORD = `pw-${"x".repeat(10)}`;
const ADA = { id: "l1", site: "https://example.com", username: "ada" };

describe("saved logins (ADR 0093)", () => {
  it("/logins lists them by number, and says what to do first", async () => {
    const logins = mock()
      .mockResolvedValueOnce({ set_up: false, unlocked: false, logins: [] })
      .mockResolvedValue({ set_up: true, unlocked: false, logins: [ADA] });
    await using s = await screen(fakeClient({ logins }), { width: 140 });
    await enter(s, "/logins");
    await until(s, "No login vault yet");
    await enter(s, "/logins");
    await until(s, "1. ada on https://example.com");
    await until(s, "The login vault is locked");
  });

  it("unlocks at a hidden prompt: the passphrase is never drawn, logged or kept", async () => {
    const loginsUnlock = mock(async (_p: string) => ({ set_up: true, unlocked: true, logins: [] }));
    const client = fakeClient({
      logins: async () => ({ set_up: true, unlocked: false, logins: [ADA] }),
      loginsUnlock,
    });
    await using s = await screen(client, { width: 140 });
    await enter(s, "/logins unlock");
    await until(s, "Paste your vault passphrase (hidden)");
    let frames = "";
    await type(s, PASSPHRASE);
    frames += await until(s, `${PASSPHRASE.length} characters`);
    await press(s, "RETURN");
    frames += await until(s, "The login vault is unlocked");
    expect(loginsUnlock).toHaveBeenCalledWith(PASSPHRASE);
    expect(frames).not.toContain(PASSPHRASE);
    await gone(s, "(hidden)");
    await until(s, "Message Enzo");
  });

  it("the first /logins unlock sets the vault up, and a refusal shows its reason", async () => {
    const loginsSetup = mock(async (_p: string) => {
      throw new GatewayError("HTTP 422: The passphrase needs at least 12 characters", 422);
    });
    await using s = await screen(fakeClient({ loginsSetup }), { width: 140 });
    await enter(s, "/logins unlock");
    await until(s, "Paste your new vault passphrase (12+ characters) (hidden)");
    await type(s, "short");
    await press(s, "RETURN");
    await until(s, "needs at least 12 characters");
    expect(loginsSetup).toHaveBeenCalledWith("short");
  });

  it("keeps spaces inside a pasted passphrase", async () => {
    const loginsSetup = mock(async (_p: string) => ({ set_up: true, unlocked: true, logins: [] }));
    await using s = await screen(fakeClient({ loginsSetup }), { width: 140 });
    await enter(s, "/logins unlock");
    await until(s, "(hidden)");
    await paste(s, "correct horse battery staple\n");
    await press(s, "RETURN");
    await until(s, "set up and unlocked");
    expect(loginsSetup).toHaveBeenCalledWith("correct horse battery staple");
  });

  it("/logins add asks for the password at a hidden prompt, never on the command line", async () => {
    const loginAdd = mock(async (site: string, username: string, _p: string) => ({
      id: "l2",
      site,
      username,
    }));
    await using s = await screen(fakeClient({ loginAdd }), { width: 140 });
    await enter(s, "/logins add https://example.com ada");
    await until(s, "Paste your password for ada on https://example.com (hidden)");
    let frames = "";
    await type(s, PASSWORD);
    await press(s, "RETURN");
    frames += await until(s, "Saved the login for ada on https://example.com");
    expect(loginAdd).toHaveBeenCalledWith("https://example.com", "ada", PASSWORD);
    expect(frames).not.toContain(PASSWORD);
    // A password typed after the username is refused and never sent.
    await enter(s, `/logins add https://example.com ada ${PASSWORD}`);
    const shown = await until(s, "Usage: /logins");
    expect(loginAdd).toHaveBeenCalledTimes(1);
    expect(shown).toContain("/logins add <site> <username>");
  });

  it("locks, and deletes by the number /logins shows, also while locked", async () => {
    const loginsLock = mock(async () => ({ set_up: true, unlocked: false, logins: [ADA] }));
    const loginDelete = mock(async (_id: string) => ({
      set_up: true,
      unlocked: false,
      logins: [],
    }));
    const client = fakeClient({
      logins: async () => ({ set_up: true, unlocked: false, logins: [ADA] }),
      loginsLock,
      loginDelete,
    });
    await using s = await screen(client, { width: 140 });
    await enter(s, "/logins lock");
    await until(s, "The login vault is locked.");
    expect(loginsLock).toHaveBeenCalledTimes(1);
    await enter(s, "/logins delete 2");
    await until(s, "There is no login number 2");
    expect(loginDelete).not.toHaveBeenCalled();
    await enter(s, "/logins delete 1");
    await until(s, "Forgot the login for ada on https://example.com");
    expect(loginDelete).toHaveBeenCalledWith("l1");
    await enter(s, "/logins frobnicate");
    await until(s, "Usage: /logins, /logins unlock");
  });

  it("Esc cancels the prompt and nothing is sent", async () => {
    const loginsUnlock = mock(async (_p: string) => ({ set_up: true, unlocked: true, logins: [] }));
    const client = fakeClient({
      logins: async () => ({ set_up: true, unlocked: false, logins: [] }),
      loginsUnlock,
    });
    await using s = await screen(client, { width: 140 });
    await enter(s, "/logins unlock");
    await until(s, "(hidden)");
    await type(s, PASSPHRASE);
    await press(s, "ESCAPE");
    await gone(s, "(hidden)");
    expect(loginsUnlock).not.toHaveBeenCalled();
  });
});
