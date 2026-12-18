import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { BrandMark, hasMark } from "./BrandMark.tsx";
import { quietLine } from "./Quiet.tsx";

afterEach(cleanup);

describe("BrandMark", () => {
  it("draws a known service's mark, hidden from screen readers", () => {
    const { container } = render(<BrandMark name="Notion" label="Notion" />);
    const tile = container.querySelector(".brand-mark");
    expect(tile?.getAttribute("aria-hidden")).toBe("true");
    expect(tile?.querySelector("svg path")?.getAttribute("d")).toBeTruthy();
    expect(hasMark("github")).toBe(true);
  });

  it("falls back to the first letter for a service with no mark", () => {
    const { container } = render(<BrandMark name="openai" label="OpenAI" />);
    expect(container.querySelector("svg")).toBeNull();
    expect(container.querySelector(".brand-letter")?.textContent).toBe("O");
    expect(hasMark("openai")).toBe(false);
  });
});

describe("quietLine", () => {
  const none = { start: null, end: null, days: [], feed_only: [], held: 0 };
  it("says off when nothing is set, never the times in the form", () => {
    expect(quietLine(none)).toBe("Off: Enzo can notify you at any time.");
    expect(quietLine({ ...none, feed_only: ["brief"] })).toMatch(/^Off/);
  });
  it("names hours and days when they are on", () => {
    expect(quietLine({ ...none, start: "22:00", end: "07:00", days: ["sat"], held: 2 })).toBe(
      "Quiet 22:00-07:00 and on Sat: reports wait in the Feed, reminders still notify. 2 waiting for the morning.",
    );
  });
});
