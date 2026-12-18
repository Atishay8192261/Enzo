import { type BrowserInput, GatewayError } from "@enzo/sdk";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FRAME_MS, keyName, reason, TakeControl } from "./Control.tsx";

let made = 0;

beforeEach(() => {
  vi.useFakeTimers();
  made = 0;
  URL.createObjectURL = vi.fn(() => `blob:frame-${++made}`);
  URL.revokeObjectURL = vi.fn();
  // jsdom lays nothing out: the frame is 800×600 CSS pixels, drawn at 400×300.
  Object.defineProperty(HTMLImageElement.prototype, "naturalWidth", {
    configurable: true,
    get: () => 800,
  });
  Object.defineProperty(HTMLImageElement.prototype, "naturalHeight", {
    configurable: true,
    get: () => 600,
  });
  HTMLImageElement.prototype.getBoundingClientRect = () =>
    ({ left: 100, top: 50, width: 400, height: 300 }) as DOMRect;
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const png = () => new Blob(["x"], { type: "image/png" });
const refused = (status: number, detail: string) =>
  new GatewayError(`/conversations/c1/browser/control failed: HTTP ${status}: ${detail}`, status);

function fake(over: Partial<Record<string, unknown>> = {}) {
  const sent: BrowserInput[] = [];
  const client = {
    takeBrowserControl: vi.fn(async () => ({
      control: "k1",
      site: "shop.test",
      idle_s: 300,
      max_s: 1200,
    })),
    browserControlFrame: vi.fn(async () => png()),
    browserControlInput: vi.fn(async (_chat: string, _control: string, input: BrowserInput) => {
      sent.push(structuredClone(input));
    }),
    handBackBrowser: vi.fn(async () => true),
    ...over,
  };
  return { client, sent };
}

describe("taking control of Enzo's browser", () => {
  it("takes control, shows the page, and sends a click where it lands on the page", async () => {
    const { client, sent } = fake();
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    expect(client.takeBrowserControl).toHaveBeenCalledWith("c1");
    expect(screen.getByText("You're in control")).toBeTruthy();
    expect(screen.getByText("on shop.test")).toBeTruthy();
    const frame = screen.getByAltText("Enzo's browser, which you control now");
    expect(client.browserControlFrame).toHaveBeenCalledWith("c1", "k1");
    // Drawn at half size from (100, 50): (300, 200) on screen is (400, 300) on the page.
    fireEvent.click(frame, { clientX: 300, clientY: 200, detail: 1 });
    await tick(0);
    expect(sent).toEqual([{ kind: "click", x: 400, y: 300, count: 1 }]);
    // A point outside the picture sends nothing.
    fireEvent.click(frame, { clientX: 20, clientY: 20, detail: 1 });
    await tick(0);
    expect(sent).toHaveLength(1);
  });

  it("asks for the next frame only after the last one came, no faster than the floor", async () => {
    const { client } = fake();
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    expect(client.browserControlFrame).toHaveBeenCalledTimes(1);
    await tick(FRAME_MS - 1);
    expect(client.browserControlFrame).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(client.browserControlFrame).toHaveBeenCalledTimes(2);
  });

  it("types text, sends plain keys, and lets no shortcut through", async () => {
    const { client, sent } = fake();
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    const box = screen.getByLabelText("Type into the page") as HTMLTextAreaElement;
    box.value = "hello";
    fireEvent.input(box);
    expect(box.value).toBe("");
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.keyDown(box, { key: "Tab", shiftKey: true });
    fireEvent.keyDown(box, { key: "s", metaKey: true });
    fireEvent.keyDown(box, { key: "F5" });
    await tick(0);
    expect(sent).toEqual([
      { kind: "type", text: "hello" },
      { kind: "key", key: "Enter" },
      { kind: "key", key: "Shift+Tab" },
    ]);
  });

  it("sends inputs one at a time, in order, joining text typed while one is out", async () => {
    let release: () => void = () => {};
    const sent: BrowserInput[] = [];
    const { client } = fake({
      browserControlInput: vi.fn(async (_c: string, _k: string, input: BrowserInput) => {
        sent.push(structuredClone(input));
        if (sent.length === 1) await new Promise<void>((r) => (release = r));
      }),
    });
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    const box = screen.getByLabelText("Type into the page") as HTMLTextAreaElement;
    for (const text of ["a", "b", "c"]) {
      box.value = text;
      fireEvent.input(box);
    }
    await tick(0);
    expect(sent).toEqual([{ kind: "type", text: "a" }]);
    release();
    await tick(0);
    expect(sent).toEqual([
      { kind: "type", text: "a" },
      { kind: "type", text: "bc" },
    ]);
  });

  it("says plainly when the page is off the approved sites, and only Back is sent", async () => {
    const { client, sent } = fake({
      browserControlFrame: vi.fn(async () => {
        throw refused(409, "the page is on evil.test, which is not an approved site");
      }),
    });
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    expect(screen.getByRole("alert").textContent).toMatch(
      /isn't one Enzo may use, so Chrome shows its own error page\. Only Back works here\./,
    );
    const box = screen.getByLabelText("Type into the page") as HTMLTextAreaElement;
    box.value = "x";
    fireEvent.input(box);
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    await tick(0);
    expect(sent).toEqual([{ kind: "back" }]);
  });

  it("shows that control ended when the server ended it", async () => {
    const { client } = fake({
      browserControlFrame: vi.fn(async () => {
        throw refused(409, "you do not have control of this browser now: take control again");
      }),
    });
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    expect(screen.getByRole("alert").textContent).toBe(
      "Control ended, so Enzo has the browser again.",
    );
    await tick(FRAME_MS * 4);
    expect(client.browserControlFrame).toHaveBeenCalledTimes(1);
  });

  it("shows the server's reason when control can't start", async () => {
    const onEnd = vi.fn();
    const { client } = fake({
      takeBrowserControl: vi.fn(async () => {
        throw refused(409, "busy: Enzo is in the middle of a step");
      }),
    });
    render(<TakeControl client={client} chat="c1" onEnd={onEnd} />);
    await tick(0);
    expect(screen.getByRole("alert").textContent).toBe("Busy: Enzo is in the middle of a step");
    expect(client.browserControlFrame).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onEnd).toHaveBeenCalled();
  });

  it("hands back on Hand back, and when the view goes away", async () => {
    const onEnd = vi.fn();
    const { client } = fake();
    const { unmount } = render(<TakeControl client={client} chat="c1" onEnd={onEnd} />);
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Hand back" }));
    await tick(0);
    expect(client.handBackBrowser).toHaveBeenCalledWith("c1");
    expect(onEnd).toHaveBeenCalled();
    unmount();
    expect(client.handBackBrowser).toHaveBeenCalledTimes(2);
  });

  it("shows the time left only near the end", async () => {
    const { client } = fake({
      takeBrowserControl: vi.fn(async () => ({
        control: "k1",
        site: "shop.test",
        idle_s: 90,
        max_s: 1200,
      })),
    });
    render(<TakeControl client={client} chat="c1" onEnd={() => {}} />);
    await tick(0);
    expect(screen.queryByRole("timer")).toBeNull();
    await tick(31_000);
    expect(screen.getByRole("timer").textContent).toBe("0:59 left");
  });
});

describe("the helpers", () => {
  it("names keys as the server does", () => {
    expect(keyName({ key: "Tab", shiftKey: false })).toBe("Tab");
    expect(keyName({ key: "Tab", shiftKey: true })).toBe("Shift+Tab");
    expect(keyName({ key: "ArrowDown", shiftKey: false })).toBe("ArrowDown");
    expect(keyName({ key: "a", shiftKey: false })).toBeNull();
  });

  it("keeps only the server's words from a refusal", () => {
    expect(reason(refused(429, "too fast: ask for the next picture in a moment"))).toBe(
      "Too fast: ask for the next picture in a moment",
    );
  });
});
