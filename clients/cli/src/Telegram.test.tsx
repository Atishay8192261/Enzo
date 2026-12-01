import { describe, expect, it, mock } from "bun:test";
import { enter, fakeClient, screen, telegramOf, until } from "./testing.tsx";

describe("/telegram (ADR 0046)", () => {
  it("says how to set up a bot when there is none", async () => {
    const telegram = mock(async () => telegramOf({ connected: false, bot: null }));
    await using s = await screen(fakeClient({ telegram }), { height: 40 });
    await enter(s, "/telegram");
    const card = await until(s, "Telegram: not set up.");
    expect(card).toContain("@BotFather");
    expect(card).toContain("/login telegram");
  });

  it("shows who asked for a code, then pairs with the code in this computer's zone", async () => {
    const telegram = mock(async () => telegramOf({ waiting: ["Ana (@ana)"] }));
    const pairTelegram = mock(async (_code: string, _zone?: string) =>
      telegramOf({ paired: true, owner: "Ana (@ana)" }),
    );
    await using s = await screen(fakeClient({ telegram, pairTelegram }), { height: 40 });
    await enter(s, "/telegram");
    const card = await until(s, "connected, not paired yet");
    expect(card).toContain("Asked for a code: Ana (@ana).");
    await enter(s, "/telegram pair 123456");
    await until(s, "Paired: Enzo now answers Ana (@ana) on Telegram, and no one else.");
    expect(pairTelegram.mock.calls[0]?.[0]).toBe("123456");
    expect(pairTelegram.mock.calls[0]?.[1]).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone);
  });

  it("refuses a code that is not six digits without calling the gateway", async () => {
    const pairTelegram = mock(async () => telegramOf());
    await using s = await screen(fakeClient({ pairTelegram }), { height: 40 });
    await enter(s, "/telegram pair 12ab");
    await until(s, "Usage: /telegram [pair <code>|deliver on|deliver off|unpair]");
    expect(pairTelegram).not.toHaveBeenCalled();
  });

  it("turns deliveries off and on, and unpairs", async () => {
    const telegramDeliver = mock(async (on: boolean) => telegramOf({ paired: true, deliver: on }));
    const unpairTelegram = mock(async () => telegramOf());
    await using s = await screen(fakeClient({ telegramDeliver, unpairTelegram }), { height: 40 });
    await enter(s, "/telegram deliver off");
    await until(s, "Reminders and reports stay here; Telegram is for chatting.");
    expect(telegramDeliver.mock.calls[0]?.[0]).toBe(false);
    await enter(s, "/telegram unpair");
    await until(s, "Enzo no longer answers anyone on Telegram.");
    expect(unpairTelegram).toHaveBeenCalledTimes(1);
  });

  it("asks for the bot token, not an API key, at the hidden prompt", async () => {
    await using s = await screen(
      fakeClient({
        connections: async () => [
          {
            provider: "telegram",
            connected: false,
            method: null,
            connected_at: null,
            methods: ["api_key"],
            models: [],
            tools: [],
            purpose: "talk to Enzo from Telegram",
            label: null,
          },
        ],
      }),
      { height: 40 },
    );
    await enter(s, "/login telegram");
    await until(s, "Paste your bot's token from @BotFather below");
  });
});
