import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useMemo } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LensButton, LensFrame, RETRY_MS, useLens } from "./Lens.tsx";

let made = 0;
const revoked: string[] = [];

beforeEach(() => {
  vi.useFakeTimers();
  made = 0;
  revoked.length = 0;
  URL.createObjectURL = vi.fn(() => `blob:page-${++made}`);
  URL.revokeObjectURL = vi.fn((u: string) => void revoked.push(u));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function Harness({
  preview,
  on = true,
  shown = true,
  chat = "c1",
  attention = false,
  onStop = () => {},
  control = false,
}: {
  preview: (id: string) => Promise<Blob | null>;
  on?: boolean;
  shown?: boolean;
  chat?: string;
  attention?: boolean;
  onStop?: () => void;
  control?: boolean;
}) {
  const client = useMemo(() => ({ browserPreview: preview }), [preview]);
  const lens = useLens(client, chat, on, shown);
  return (
    <>
      <LensFrame lens={lens} onStop={onStop} control={control} />
      <LensButton lens={lens} attention={attention} control={control} />
      {lens.controlling && <p>in control</p>}
    </>
  );
}

/** The gateway's pace: it answers with the next picture this much after it is asked. */
const PACE_MS = 100;
const picture = () => new Blob(["x"], { type: "image/jpeg" });
/** A gateway that answers as the real one does: at once first, then at its own pace. */
const live = () => {
  let asked = 0;
  return vi.fn(async (_chat: string) => {
    if (asked++) await new Promise((r) => setTimeout(r, PACE_MS));
    return picture();
  });
};
const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("the browser lens", () => {
  it("moves with the page while the step runs, revokes the old picture, and stops with the step", async () => {
    const preview = live();
    const { rerender } = render(<Harness preview={preview} />);
    const shows = () => screen.getByAltText("What the browser shows now").getAttribute("src");
    await tick(0);
    expect(shows()).toBe("blob:page-1");
    await tick(PACE_MS);
    expect(shows()).toBe("blob:page-2");
    expect(revoked).toEqual(["blob:page-1"]);
    // Ten more in the time the gateway needs for ten: nothing here slows its pace down.
    await tick(PACE_MS * 10 + 10);
    expect(shows()).toBe("blob:page-12");
    const asked = preview.mock.calls.length;
    rerender(<Harness preview={preview} on={false} />);
    await tick(0);
    expect(revoked).toContain("blob:page-12");
    expect(screen.queryByAltText("What the browser shows now")).toBeNull();
    await tick(PACE_MS * 30);
    expect(preview).toHaveBeenCalledTimes(asked);
  });

  it("asks nothing while the tab is hidden, and looks at once when it is shown again", async () => {
    const preview = live();
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    render(<Harness preview={preview} />);
    await tick(PACE_MS);
    const asked = preview.mock.calls.length;
    hidden.mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    await tick(PACE_MS * 50);
    expect(preview).toHaveBeenCalledTimes(asked);
    hidden.mockReturnValue(false);
    document.dispatchEvent(new Event("visibilitychange"));
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(asked + 1);
    await tick(PACE_MS * 2);
    expect(preview.mock.calls.length).toBeGreaterThan(asked + 1);
    hidden.mockRestore();
  });

  it("stops looking while the chat is off screen, keeps its state, and looks at once on return", async () => {
    const preview = live();
    const { rerender } = render(<Harness preview={preview} />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    rerender(<Harness preview={preview} shown={false} />);
    const asked = preview.mock.calls.length;
    await tick(PACE_MS * 50);
    expect(preview).toHaveBeenCalledTimes(asked);
    rerender(<Harness preview={preview} />);
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(asked + 1);
    expect(screen.queryByRole("button", { name: "Minimize" })).toBeNull();
    expect(screen.getByRole("button", { name: "Open the browser" })).toBeTruthy();
  });

  it("stops when the chat changes or the component unmounts", async () => {
    const preview = live();
    const { rerender, unmount } = render(<Harness preview={preview} />);
    await tick(0);
    rerender(<Harness preview={preview} chat="c2" />);
    await tick(0);
    expect(preview).toHaveBeenLastCalledWith("c2");
    unmount();
    const calls = preview.mock.calls.length;
    await tick(PACE_MS * 30);
    expect(preview).toHaveBeenCalledTimes(calls);
    expect(revoked.length).toBe(made);
  });

  it("keeps the last picture when the page cannot be shown, and hides the frame on no browser task", async () => {
    const preview = vi
      .fn<(id: string) => Promise<Blob | null>>()
      .mockResolvedValueOnce(picture())
      .mockRejectedValueOnce(new Error("the page is still opening"))
      .mockResolvedValueOnce(null);
    render(<Harness preview={preview} />);
    await tick(0);
    await tick(RETRY_MS / 2);
    expect(screen.getByAltText("What the browser shows now")).toBeTruthy();
    expect(revoked).toEqual([]);
    await tick(RETRY_MS);
    expect(screen.queryByAltText("What the browser shows now")).toBeNull();
  });

  it("minimizes to a lens, opens large, and closes with Escape or ×", async () => {
    render(<Harness preview={async () => picture()} />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    expect(screen.queryByRole("button", { name: "Minimize" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open the browser" }));
    expect(screen.getByRole("dialog", { name: "Browser" })).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open the browser" }));
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Open the browser" })).toBeTruthy();
  });

  it("shows the attention state while an approval waits", async () => {
    render(<Harness preview={async () => picture()} attention />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    const lens = screen.getByRole("button", { name: "Open the browser: it needs you" });
    expect(lens.className).toContain("attention");
    expect(lens.textContent).toContain("△");
  });

  it("Stop calls stop", async () => {
    const onStop = vi.fn();
    render(<Harness preview={async () => picture()} onStop={onStop} />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledTimes(1);
  });
  it("shows the frame while the browser opens, then the first picture in its place", async () => {
    let answer: (b: Blob | null) => void = () => {};
    const preview = vi.fn(
      () =>
        new Promise<Blob | null>((done) => {
          answer = done;
        }),
    );
    const onStop = vi.fn();
    render(<Harness preview={preview} onStop={onStop} />);
    await tick(0);
    expect(screen.getByRole("status").textContent).toBe("Opening the browser…");
    expect(screen.queryByAltText("What the browser shows now")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledTimes(1);
    // Minimized before the first picture: the dot brings the frame back, not a large view.
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open the browser" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status")).toBeTruthy();
    await act(async () => answer(picture()));
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByAltText("What the browser shows now").getAttribute("src")).toBe(
      "blob:page-1",
    );
  });

  it("drops the opening frame when the gateway says there is no browser task", async () => {
    render(<Harness preview={async () => null} />);
    expect(screen.getByRole("status")).toBeTruthy();
    await tick(0);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("figure")).toBeNull();
  });

  it("shows no opening frame when the step is not running", () => {
    render(<Harness preview={async () => picture()} on={false} />);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("offers Take control on a picture, and stops looking while the user has control", async () => {
    const preview = live();
    const { rerender } = render(<Harness preview={preview} />);
    await tick(0);
    expect(screen.queryByRole("button", { name: "Take control" })).toBeNull();
    rerender(<Harness preview={preview} control />);
    fireEvent.click(screen.getByRole("button", { name: "Take control" }));
    expect(screen.getByText("in control")).toBeTruthy();
    const looked = preview.mock.calls.length;
    await tick(PACE_MS * 30);
    expect(preview).toHaveBeenCalledTimes(looked);
  });

  it("offers Take control in the large view too", async () => {
    render(<Harness preview={async () => picture()} control />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    fireEvent.click(screen.getByRole("button", { name: "Open the browser" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take control" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("in control")).toBeTruthy();
  });
});
