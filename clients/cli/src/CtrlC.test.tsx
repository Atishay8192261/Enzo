/** Ctrl+C everywhere in the terminal app (#417, #418): it clears or closes what is open, and only
 * quits from an empty message box or from setup, the way a new user expects. */
import { describe, expect, it, mock } from "bun:test";
import { done, enter, events, fakeClient, gone, press, screen, type, until } from "./testing.tsx";

describe("Ctrl+C with text in the box (#417)", () => {
  it("clears the box and stays open after a message was sent in this run", async () => {
    const onQuit = mock(() => {});
    const send = () => events(done({ text: "Hello back" }));
    await using s = await screen(fakeClient({ send }), { onQuit });
    await enter(s, "hi there");
    await until(s, "Hello back");
    await type(s, "half a thought");
    await until(s, "❯ half a thought");
    await press(s, "c", { ctrl: true });
    await until(s, "❯ Message Enzo");
    expect(onQuit).not.toHaveBeenCalled();
    // An empty box still quits.
    await press(s, "c", { ctrl: true });
    expect(onQuit).toHaveBeenCalledTimes(1);
  });
});

describe("Ctrl+C where it did nothing (#418)", () => {
  it("quits from the setup screen, like Ctrl+D", async () => {
    const onQuit = mock(() => {});
    const setup = mock(async () => ({ done: false, finished_at: null, mac: false }));
    await using s = await screen(fakeClient({ setup }), { ready: "Set up Enzo", onQuit });
    await press(s, "c", { ctrl: true });
    expect(onQuit).toHaveBeenCalledTimes(1);
  });

  it("closes the command palette and leaves Enzo open", async () => {
    const onQuit = mock(() => {});
    await using s = await screen(fakeClient(), { onQuit });
    await press(s, "p", { ctrl: true });
    await until(s, "Type to filter");
    await press(s, "c", { ctrl: true });
    await gone(s, "Type to filter");
    expect(onQuit).not.toHaveBeenCalled();
    await type(s, "still here");
    await until(s, "❯ still here");
  });

  it("closes the chat list and leaves Enzo open", async () => {
    const onQuit = mock(() => {});
    await using s = await screen(fakeClient(), { onQuit });
    await press(s, "r", { ctrl: true });
    await until(s, "Your chats");
    await press(s, "c", { ctrl: true });
    await gone(s, "Your chats");
    expect(onQuit).not.toHaveBeenCalled();
    await type(s, "still here");
    await until(s, "❯ still here");
  });
});

describe("Ctrl+C at setup's hidden key box (#418)", () => {
  it("first closes the box, then quits, and never sends the key", async () => {
    const onQuit = mock(() => {});
    const connect = mock(async () => ({ replaced: null }));
    const setup = mock(async () => ({ done: false, finished_at: null, mac: false }));
    await using s = await screen(fakeClient({ setup, connect }), {
      ready: "Set up Enzo",
      onQuit,
      width: 100,
    });
    await until(s, "Claude API key");
    await press(s, "2");
    await type(s, "abc");
    await until(s, "3 characters");
    await press(s, "c", { ctrl: true });
    await gone(s, "3 characters");
    expect(onQuit).not.toHaveBeenCalled();
    await press(s, "c", { ctrl: true });
    expect(onQuit).toHaveBeenCalledTimes(1);
    expect(connect).not.toHaveBeenCalled();
  });
});
