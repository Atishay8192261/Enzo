import type { MediaClient } from "@enzo/chat";
import type { MediaMaker, MediaOverview } from "@enzo/sdk";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Media } from "./Media.tsx";

afterEach(cleanup);

const maker = (over: Partial<MediaMaker>): MediaMaker => ({
  name: "openai-image",
  kind: "image",
  provider: "openai",
  account: "OpenAI",
  model: "gpt-image-2",
  recommended: true,
  available: true,
  connected: true,
  note: null,
  price: null,
  ...over,
});

const overview: MediaOverview = {
  spent_today_usd: 0,
  limit_usd: 2,
  limit_chosen: false,
  made_today: 0,
  unknown_costs_today: 0,
  makers: [
    maker({}),
    maker({
      name: "xai-video",
      kind: "video",
      provider: "xai",
      account: "xAI",
      model: "grok-v",
      connected: false,
    }),
    maker({
      name: "sora",
      kind: "video",
      model: "sora-2",
      available: false,
      note: "Not offered now",
    }),
  ],
  recent: [],
};

describe("Images and videos", () => {
  it("shows each maker as a row: the model, what it makes with which account, and its state", async () => {
    const client = {
      media: vi.fn(async () => overview),
      setMediaLimit: vi.fn(),
    } as unknown as MediaClient;
    render(<Media client={client} />);
    const rows = await screen.findAllByRole("listitem");
    expect(rows).toHaveLength(3);
    const [ready, off, gone] = rows as [HTMLElement, HTMLElement, HTMLElement];
    expect(within(ready).getByText("gpt-image-2")).toBeTruthy();
    expect(within(ready).getByText("Images · OpenAI")).toBeTruthy();
    expect(within(ready).getByText("Ready").className).toContain("working");
    expect(within(off).getByText("Videos · xAI")).toBeTruthy();
    expect(within(off).getByText("Not connected").className).not.toContain("working");
    expect(within(gone).getByText("Not available").title).toBe("Not offered now");
  });
});
