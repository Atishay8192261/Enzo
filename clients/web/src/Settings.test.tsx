import type { Spend, Spending } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Settings } from "./Settings.tsx";

afterEach(cleanup);

const spend = (calls: number, cost_usd: number): Spend =>
  ({ calls, cost_usd, plan_calls: 0, plan_estimate_usd: 0, unpriced: 0 }) as Spend;
const report = (week: Spend) => ({ week }) as Spending;

function page(spending?: { spending: ReturnType<typeof vi.fn> }) {
  const onSection = vi.fn();
  render(
    <Settings
      section={null}
      onSection={onSection}
      version="1.2.3"
      update={null}
      content={() => []}
      spending={spending as never}
    />,
  );
  return onSection;
}

describe("Settings header: this week's spend (ADR 0110)", () => {
  it("says what Enzo spent this week and opens Spending", async () => {
    const client = { spending: vi.fn(async () => report(spend(12, 0.42))) };
    const onSection = page(client);
    const line = await screen.findByRole("button", { name: "This week: $0.42. Open Spending" });
    fireEvent.click(line);
    expect(onSection).toHaveBeenCalledWith("Spending");
  });

  it("says nothing was spent when no model was used", async () => {
    page({ spending: vi.fn(async () => report(spend(0, 0))) });
    expect(await screen.findByText("Nothing spent this week")).toBeTruthy();
  });

  it("shows no line when the spend can't be read, or there is no client", async () => {
    const client = { spending: vi.fn(async () => Promise.reject(new Error("down"))) };
    page(client);
    await vi.waitFor(() => expect(client.spending).toHaveBeenCalled());
    expect(screen.queryByText(/this week/i)).toBeNull();
    cleanup();
    page();
    expect(screen.getByText("Enzo 1.2.3")).toBeTruthy();
    expect(screen.queryByText(/this week/i)).toBeNull();
  });
});
