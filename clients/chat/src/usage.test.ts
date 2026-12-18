import type { Spend } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import { NO_USAGE } from "./chat.ts";
import {
  describeStats,
  describeTotals,
  fallbackWords,
  formatClock,
  formatDuration,
  formatSpend,
  formatTokens,
  spendTokens,
  spendWords,
} from "./usage.ts";

const used = {
  ...NO_USAGE,
  calls: 1,
  input_tokens: 1388,
  output_tokens: 81,
  models: ["gpt-6.2-sol"],
};

describe("usage in words (#49)", () => {
  it("reads numbers the way people do", () => {
    expect([0, 812, 1388, 9999, 12_345, 123_456, 1_234_567].map(formatTokens)).toEqual([
      "0",
      "812",
      "1,388",
      "9,999",
      "12.3k",
      "123k",
      "1.2M",
    ]);
    expect([850, 3400, 59_900, 125_000].map(formatDuration)).toEqual([
      "850ms",
      "3.4s",
      "59.9s",
      "2m 05s",
    ]);
    expect(formatClock("2026-11-20T09:05:00Z")).toMatch(/^\d{1,2}[:.]\d{2}/);
  });

  it("says who paid, and never shows an unknown price as free", () => {
    expect(formatSpend({ ...used, cost_usd: 0.0021 })).toBe("$0.0021");
    expect(formatSpend({ ...used, cost_usd: 0.42 })).toBe("$0.42");
    expect(formatSpend({ ...used, cost_usd: 0, plan: true })).toBe("ChatGPT plan");
    expect(formatSpend({ ...used, cost_usd: 0.01, plan: true })).toBe("$0.01 + ChatGPT plan");
    // #92: what the plan's reply would cost on an API key, so heavy tasks show their price.
    expect(formatSpend({ ...used, cost_usd: 0, plan: true, plan_estimate_usd: 0.4 })).toBe(
      "ChatGPT plan (≈ $0.40 on an API key)",
    );
    expect(formatSpend({ ...used, cost_usd: 0, plan: true, plan_estimate_usd: null })).toBe(
      "ChatGPT plan",
    );
    expect(formatSpend({ ...used, cost_usd: null })).toBe("cost unknown");
    expect(formatSpend({ ...used, cost_usd: 0 })).toBe("no charge");
    expect(formatSpend(NO_USAGE)).toBe(""); // nothing was asked of any model
  });

  it("a live reply shows model, first word, total time, tokens and cost", () => {
    const item = {
      role: "assistant" as const,
      text: "hi",
      stats: {
        usage: { ...used, cost_usd: 0.0021, cached_input_tokens: 1000 },
        firstWordMs: 1100,
        totalMs: 3400,
      },
    };
    expect(describeStats(item)).toEqual([
      "gpt-6.2-sol",
      "first word 1.1s",
      "3.4s",
      "1,388 in · 81 out",
      "1,000 cached",
      "$0.0021",
    ]);
  });

  it("a reopened reply shows the models' own time instead of waiting time", () => {
    const item = {
      role: "assistant" as const,
      text: "hi",
      stats: { usage: { ...used, model_ms: 5017, plan: true } },
    };
    expect(describeStats(item)).toEqual([
      "gpt-6.2-sol",
      "5.0s model time",
      "1,388 in · 81 out",
      "ChatGPT plan",
    ]);
    expect(describeStats({ role: "assistant", text: "no stats" })).toEqual([]);
    // a reply no model was asked for (no account connected) says only that
    expect(describeStats({ role: "notice", text: "x", stats: { usage: NO_USAGE } })).toEqual([]);
    expect(
      describeStats({ role: "notice", text: "x", stats: { usage: NO_USAGE, totalMs: 40 } }),
    ).toEqual([]);
  });

  it("sums a chat up in one line", () => {
    expect(describeTotals({ ...used, cost_usd: 0.04 })).toBe("1,469 tokens · $0.04");
    expect(describeTotals(NO_USAGE)).toBe("");
  });
});

describe("spendWords", () => {
  const none: Spend = {
    cost_usd: 0,
    unpriced: 0,
    plan_calls: 0,
    plan_estimate_usd: 0,
    plan_unestimated: 0,
    calls: 0,
    input_tokens: 0,
    output_tokens: 0,
    cached_input_tokens: 0,
  };
  it("says what keys paid, what had no price, and what a plan covered", () => {
    expect(spendWords(none)).toBe("nothing yet");
    expect(spendWords({ ...none, calls: 3, cost_usd: 1.2 })).toBe("$1.20");
    expect(spendWords({ ...none, calls: 2, cost_usd: 0 })).toBe("$0.00"); // priced and free
    expect(spendWords({ ...none, calls: 3, cost_usd: 0.4, unpriced: 1 })).toBe(
      "$0.40 · 1 call with no known price",
    );
    // Nothing priced was paid: no "$0.00" in front of the unknown.
    expect(spendWords({ ...none, calls: 2, unpriced: 2 })).toBe("2 calls with no known price");
    expect(spendWords({ ...none, calls: 18, plan_calls: 18, plan_estimate_usd: 0.9 })).toBe(
      "18 calls on your ChatGPT plan (≈$0.90 on a key)",
    );
    expect(spendWords({ ...none, calls: 1, plan_calls: 1 })).toBe("1 call on your ChatGPT plan");
    // Found live: older plan calls kept no estimate, and 243 calls read as ≈$0.139 in all.
    expect(
      spendWords({
        ...none,
        calls: 243,
        plan_calls: 243,
        plan_estimate_usd: 0.139,
        plan_unestimated: 203,
      }),
    ).toBe("243 calls on your ChatGPT plan (≈$0.139 on a key, not counting 203 with no estimate)");
    // A charge too small to show in tenths of a cent is never read as free.
    expect(spendWords({ ...none, calls: 1, cost_usd: 0.0004 })).toBe("under $0.001");
    expect(spendWords({ ...none, calls: 1, plan_calls: 1, plan_estimate_usd: 0.0002 })).toBe(
      "1 call on your ChatGPT plan (under $0.001 on a key)",
    );
    expect(spendTokens({ ...none, input_tokens: 30_000, output_tokens: 4_100 })).toBe(
      "34.1k tokens",
    );
  });
});

describe("a fallback brain's answer is never passed off as the first choice (spec §1.3.4)", () => {
  const fallback = { answered: "gpt-6.2-sol", failed: "claude-sonnet-5-5", reason: "rate_limit" };

  it("says who answered, who was unavailable and why", () => {
    expect(fallbackWords({ ...used, fallback })).toBe(
      "Answered by gpt-6.2-sol — claude-sonnet-5-5 was unavailable (rate limit).",
    );
    expect(fallbackWords({ ...used, fallback: { ...fallback, reason: "server_error" } })).toContain(
      "(server error)",
    );
    expect(fallbackWords({ ...used, fallback: { ...fallback, reason: "timeout" } })).toContain(
      "(timeout)",
    );
    expect(fallbackWords({ ...used, fallback: { ...fallback, reason: "connection" } })).toContain(
      "(connection failed)",
    );
  });

  it("says nothing when no fallback answered", () => {
    expect(fallbackWords(used)).toBeNull();
    expect(fallbackWords({ ...used, fallback: null })).toBeNull();
    expect(fallbackWords(undefined)).toBeNull();
  });
});
