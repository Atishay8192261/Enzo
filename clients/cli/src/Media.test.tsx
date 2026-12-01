import { describe, expect, it, mock } from "bun:test";
import { enter, fakeClient, MEDIA, screen, until } from "./testing.tsx";

describe("/media (ADR 0045)", () => {
  it("shows today's spending against the limit, what was made and which accounts can", async () => {
    await using s = await screen(fakeClient(), { height: 40 });
    await enter(s, "/media");
    const card = await until(s, "Images and videos today");
    expect(card).toContain("$0.053 of your $2.00 daily limit (Enzo's default)");
    expect(card).toContain("· image · OpenAI gpt-image-2 · $0.053 · Images/fox.png");
    expect(card).toContain("image · OpenAI gpt-image-2 · ready · $0.053 an image");
    expect(card).toContain("video · OpenAI sora-2 · not available");
  });

  it("/media limit sets it, off turns it off, and nonsense shows the usage", async () => {
    const setMediaLimit = mock(async (usd: number | null) => ({
      ...MEDIA,
      limit_usd: usd,
      limit_chosen: true,
    }));
    await using s = await screen(fakeClient({ setMediaLimit }), { height: 40 });
    await enter(s, "/media limit $5");
    expect(await until(s, "Daily limit set to $5.00.")).toContain("of your $5.00 daily limit");
    expect(setMediaLimit).toHaveBeenCalledWith(5);
    await enter(s, "/media limit off");
    expect(await until(s, "Daily limit turned off.")).toContain("$0.053 (no daily limit)");
    expect(setMediaLimit).toHaveBeenLastCalledWith(null);
    await enter(s, "/media limit lots");
    await until(s, "Usage: /media limit <dollars>");
    expect(setMediaLimit).toHaveBeenCalledTimes(2);
  });
});
