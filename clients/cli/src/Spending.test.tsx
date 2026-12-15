import { describe, expect, it, mock } from "bun:test";
import type { Spending } from "@enzo/sdk";
import { spendingReply } from "./commands.ts";
import { enter, fakeClient, NO_SPEND, screen, until } from "./testing.tsx";

const REPORT: Spending = {
  zone: "Europe/Berlin",
  days: 30,
  today: { ...NO_SPEND, calls: 4, cost_usd: 0.12, input_tokens: 30_000, output_tokens: 4_100 },
  week: { ...NO_SPEND, calls: 20, cost_usd: 1.4, input_tokens: 200_000, output_tokens: 9_000 },
  total: {
    ...NO_SPEND,
    calls: 60,
    cost_usd: 4.1,
    unpriced: 2,
    plan_calls: 18,
    plan_estimate_usd: 0.9,
    input_tokens: 900_000,
    output_tokens: 40_000,
  },
  by_enzo: { ...NO_SPEND, calls: 6, cost_usd: 0.3 },
  per_day: [
    { day: "2026-12-05", spend: { ...NO_SPEND, calls: 4, cost_usd: 0.12 } },
    { day: "2026-12-01", spend: { ...NO_SPEND, calls: 3, cost_usd: 0.05 } },
  ],
  per_model: [
    {
      model: "claude-sonnet-5-5",
      provider: "anthropic",
      spend: { ...NO_SPEND, calls: 40, cost_usd: 4.1, input_tokens: 700_000 },
    },
    {
      model: "gpt-6.2-sol",
      provider: "openai",
      spend: { ...NO_SPEND, calls: 18, plan_calls: 18, plan_estimate_usd: 0.9 },
    },
  ],
  top_chats: [
    {
      id: "c1",
      title: "Plan the trip",
      by_enzo: false,
      deleted: false,
      temporary: false,
      chats: 1,
      spend: { ...NO_SPEND, calls: 9, cost_usd: 1.2 },
    },
    {
      id: "c2",
      title: "Price watch",
      by_enzo: true,
      deleted: false,
      temporary: false,
      chats: 1,
      spend: { ...NO_SPEND, calls: 6, cost_usd: 0.3 },
    },
    {
      id: "c3",
      title: null,
      by_enzo: false,
      deleted: true,
      temporary: false,
      chats: 1,
      spend: { ...NO_SPEND, calls: 1, unpriced: 1 },
    },
    {
      id: "c4",
      title: null, // the gateway never sends a temporary chat's name (ADR 0065)
      by_enzo: false,
      deleted: false,
      temporary: true,
      chats: 1,
      spend: { ...NO_SPEND, calls: 1, cost_usd: 0.05 },
    },
    {
      id: null, // the other temporary chats, one row
      title: null,
      by_enzo: false,
      deleted: false,
      temporary: true,
      chats: 3,
      spend: { ...NO_SPEND, calls: 4, cost_usd: 0.04 },
    },
  ],
};

describe("/usage (spec §13)", () => {
  it("says what Enzo spent, by model, chat and day, in this computer's zone", async () => {
    const spending = mock(async (_zone: string) => REPORT);
    await using s = await screen(fakeClient({ spending }), { width: 120, height: 50 });
    await enter(s, "/usage");
    const frame = await until(s, "Chats that cost most:");
    for (const line of [
      "Today: $0.12 · 34.1k tokens",
      "Last 7 days: $1.40 · 209k tokens",
      "Last 30 days: $4.10 · 2 calls with no known price · 18 calls on your ChatGPT",
      "On its own (scheduled tasks, watches, helpers): $0.30",
      "· claude-sonnet-5-5 (anthropic) · $4.10",
      "· Plan the trip · $1.20",
      "· Price watch (Enzo's own) · $0.30",
      "· A deleted chat · 1 call with no known price",
      "· A temporary chat · $0.05",
      "· 3 temporary chats · $0.04",
    ])
      expect(frame).toContain(line);
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    expect(spending).toHaveBeenCalledWith(zone);
  });

  it("days read as calendar days, and an empty month says so", () => {
    const text = String(spendingReply(REPORT));
    expect(text).toContain("By day (last 7 days):\n· Sat 5 Dec · $0.12");
    expect(text).toContain("· Tue 1 Dec · $0.05");
    expect(spendingReply({ ...REPORT, total: NO_SPEND })).toBe(
      "Enzo has not used a model in the last 30 days.",
    );
  });
});
