import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useMemo } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LENS_MS, LensButton, LensFrame, useLens } from "./Lens.tsx";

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

const png = () => new Blob(["x"], { type: "image/png" });
const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("the browser lens", () => {
  it("looks every 2 seconds while the step runs, revokes the old picture, and stops with the step", async () => {
    const preview = vi.fn(async () => png());
    const { rerender } = render(<Harness preview={preview} />);
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(1);
    expect(screen.getByAltText("What the browser shows now").getAttribute("src")).toBe(
      "blob:page-1",
    );
    await tick(LENS_MS);
    expect(preview).toHaveBeenCalledTimes(2);
    expect(revoked).toEqual(["blob:page-1"]);
    rerender(<Harness preview={preview} on={false} />);
    await tick(0);
    expect(revoked).toContain("blob:page-2");
    expect(screen.queryByAltText("What the browser shows now")).toBeNull();
    await tick(LENS_MS * 3);
    expect(preview).toHaveBeenCalledTimes(2);
  });

  it("asks nothing while the tab is hidden, and looks at once when it is shown again", async () => {
    const preview = vi.fn(async () => png());
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    render(<Harness preview={preview} />);
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(1);
    hidden.mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    await tick(LENS_MS * 5);
    expect(preview).toHaveBeenCalledTimes(1);
    hidden.mockReturnValue(false);
    document.dispatchEvent(new Event("visibilitychange"));
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(2);
    await tick(LENS_MS);
    expect(preview).toHaveBeenCalledTimes(3);
    hidden.mockRestore();
  });

  it("stops looking while the chat is off screen, keeps its state, and looks at once on return", async () => {
    const preview = vi.fn(async () => png());
    const { rerender } = render(<Harness preview={preview} />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    rerender(<Harness preview={preview} shown={false} />);
    await tick(LENS_MS * 5);
    expect(preview).toHaveBeenCalledTimes(1);
    rerender(<Harness preview={preview} />);
    await tick(0);
    expect(preview).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("button", { name: "Minimize" })).toBeNull();
    expect(screen.getByRole("button", { name: "Open the browser" })).toBeTruthy();
  });

  it("stops when the chat changes or the component unmounts", async () => {
    const preview = vi.fn(async () => png());
    const { rerender, unmount } = render(<Harness preview={preview} />);
    await tick(0);
    rerender(<Harness preview={preview} chat="c2" />);
    await tick(0);
    expect(preview).toHaveBeenLastCalledWith("c2");
    unmount();
    const calls = preview.mock.calls.length;
    await tick(LENS_MS * 3);
    expect(preview).toHaveBeenCalledTimes(calls);
    expect(revoked.length).toBe(made);
  });

  it("keeps the last picture on a busy answer, and hides the frame on no browser task", async () => {
    const preview = vi
      .fn<(id: string) => Promise<Blob | null>>()
      .mockResolvedValueOnce(png())
      .mockRejectedValueOnce(new Error("busy"))
      .mockResolvedValueOnce(null);
    render(<Harness preview={preview} />);
    await tick(0);
    await tick(LENS_MS);
    expect(screen.getByAltText("What the browser shows now")).toBeTruthy();
    expect(revoked).toEqual([]);
    await tick(LENS_MS);
    expect(screen.queryByAltText("What the browser shows now")).toBeNull();
  });

  it("minimizes to a lens, opens large, and closes with Escape or ×", async () => {
    render(<Harness preview={async () => png()} />);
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
    render(<Harness preview={async () => png()} attention />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    const lens = screen.getByRole("button", { name: "Open the browser: it needs you" });
    expect(lens.className).toContain("attention");
    expect(lens.textContent).toContain("△");
  });

  it("Stop calls stop", async () => {
    const onStop = vi.fn();
    render(<Harness preview={async () => png()} onStop={onStop} />);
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
    await act(async () => answer(png()));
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
    render(<Harness preview={async () => png()} on={false} />);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("offers Take control on a picture, and stops looking while the user has control", async () => {
    const preview = vi.fn(async () => png());
    const { rerender } = render(<Harness preview={preview} />);
    await tick(0);
    expect(screen.queryByRole("button", { name: "Take control" })).toBeNull();
    rerender(<Harness preview={preview} control />);
    fireEvent.click(screen.getByRole("button", { name: "Take control" }));
    expect(screen.getByText("in control")).toBeTruthy();
    const looked = preview.mock.calls.length;
    await tick(LENS_MS * 3);
    expect(preview).toHaveBeenCalledTimes(looked);
  });

  it("offers Take control in the large view too", async () => {
    render(<Harness preview={async () => png()} control />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
    fireEvent.click(screen.getByRole("button", { name: "Open the browser" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take control" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("in control")).toBeTruthy();
  });
});
