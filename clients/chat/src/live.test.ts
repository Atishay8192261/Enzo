import type { Conversation } from "@enzo/sdk";
import { beforeEach, describe, expect, it } from "vitest";
import { type ChatClient, type ChatState, initialState, reduce, toItems } from "./chat.ts";
import { LiveChat, type Outgoing, startsTurn } from "./live.ts";
import { FakeLine } from "./testing.ts";

/** One window on the fake gateway's chat: what it shows, as the reducer makes it. */
class Window {
  state: ChatState = initialState;
  readonly live: LiveChat<string>;
  #sent = 0;

  constructor(
    readonly line: FakeLine,
    readonly name = "w",
  ) {
    const client = line.client() as ChatClient;
    const read = async (found: Conversation) => {
      const messages = await client.messages(found.id);
      return {
        conversationId: found.id,
        brains: [],
        brain: null,
        items: toItems(messages),
        approvals: [],
        turn: found.turn ?? null,
        held: messages.length,
        turns: messages.filter(startsTurn).length,
        waiting: found.waiting ?? [],
      };
    };
    this.live = new LiveChat<string>(
      client,
      (action) => {
        this.state = reduce(this.state, action);
      },
      read,
      () => ({ device: name }),
    );
    line.onChange((chat) => this.live.changed(chat));
    this.open = async () => this.live.show(await read(await client.conversation(line.chat)));
  }

  readonly open: () => Promise<void>;

  /** Type and send: in a free chat at once, else into the line. */
  type(text: string, { later = false } = {}): string {
    const id = `${this.name}${++this.#sent}`;
    const message: Outgoing<string> = { id, text, images: [], later, draft: `draft of ${text}` };
    if (this.live.free) {
      this.state = reduce(this.state, { type: "user_sent", text, id });
      void this.live.send(message, async () => this.line.chat);
    } else this.live.queue(message);
    return id;
  }

  /** The chat as words: "you: …", "enzo: …", a joined message with "+". */
  get chat(): string[] {
    const who = { user: "you", assistant: "enzo", notice: "note", step: "step" };
    const said = this.state.items.map((i) => `${who[i.role]}${i.joined ? "+" : ""}: ${i.text}`);
    return this.state.draft ? [...said, `enzo…: ${this.state.draft}`] : said;
  }

  get waits(): string[] {
    return this.state.waiting.map((w) => w.text + (w.unsent ? ` (${w.unsent})` : ""));
  }
}

const settle = async () => {
  for (let n = 0; n < 60; n++) await Promise.resolve();
  await new Promise((r) => setTimeout(r, 0));
  for (let n = 0; n < 60; n++) await Promise.resolve();
};

let line: FakeLine;
let mine: Window;
beforeEach(async () => {
  line = new FakeLine();
  mine = new Window(line);
  await mine.open();
});

describe("a message sent while Enzo works (ADR 0117)", () => {
  it("joins the job after its step, where it came", async () => {
    mine.type("plan the trip");
    await settle();
    line.say("Looking. ");
    line.step("Reading");
    mine.type("only by train");
    await settle();
    expect(mine.waits).toEqual(["only by train"]);
    line.stepDone("Reading");
    line.say("By train then.");
    await settle();
    expect(mine.waits).toEqual([]);
    line.finish("By train then.");
    await settle();
    expect(mine.chat).toEqual([
      "you: plan the trip",
      "enzo: Looking. ",
      "step: Reading",
      "you+: only by train",
      "enzo: By train then.",
    ]);
    expect(mine.state.status).toBe("ready");
    expect(line.got).toEqual(["plan the trip", "only by train"]);
  });

  it("goes when Enzo is done, when it was sent for later or no step was left", async () => {
    mine.type("one");
    await settle();
    line.step("Reading");
    mine.type("later", { later: true });
    await settle();
    line.stepDone("Reading");
    await settle();
    expect(mine.waits).toEqual(["later"]);
    line.finish("One.");
    await settle();
    expect(mine.waits).toEqual([]);
    expect(mine.state.status).toBe("streaming");
    line.finish("Later done.");
    await settle();
    expect(mine.chat).toEqual([
      "you: one",
      "step: Reading",
      "enzo: One.",
      "you: later",
      "enzo: Later done.",
    ]);
  });

  it("several go in the order they were typed, one after the other is saved", async () => {
    mine.type("one");
    for (const text of ["two", "three", "four"]) mine.type(text);
    await settle();
    expect(line.sent.map((s) => s.text)).toEqual(["one", "two", "three", "four"]);
    expect(mine.waits).toEqual(["two", "three", "four"]);
    line.finish("One.");
    await settle();
    line.finish("All three.");
    await settle();
    expect(mine.chat.slice(2)).toEqual(["you: two\n\nthree\n\nfour", "enzo: All three."]);
  });

  it("what this window showed before stays: a reply's end says why it stopped", async () => {
    mine.type("one");
    await settle();
    mine.type("two", { later: true });
    await settle();
    await mine.live.stop(true);
    await settle();
    line.finish("Two.");
    await settle();
    expect(line.stops).toEqual([{ turn: "w1", replyOnly: true }]);
    expect(mine.chat).toEqual(["you: one", "note: Stopped.", "you: two", "enzo: Two."]);
  });
});

describe("what waits can be changed (ADR 0117)", () => {
  it("is taken back as it was written, and never runs", async () => {
    mine.type("one");
    const id = mine.type("two");
    await settle();
    expect(await mine.live.takeBack(id)).toEqual({ draft: "draft of two" });
    line.finish("One.");
    await settle();
    expect(line.got).toEqual(["one"]);
    expect(mine.waits).toEqual([]);
  });

  it("is taken back also while it is on its way", async () => {
    mine.type("one");
    const id = mine.type("two");
    expect(await mine.live.takeBack(id)).toEqual({ draft: "draft of two" });
    await settle();
    line.finish("One.");
    await settle();
    expect(line.got).toEqual(["one"]);
  });

  it("is not given back once Enzo has it: it would run twice", async () => {
    mine.type("one");
    await settle();
    line.step("Reading");
    const id = mine.type("two");
    await settle();
    line.stepDone("Reading");
    expect(await mine.live.takeBack(id)).toBeNull();
    await settle();
    expect(mine.chat).toContain("you+: two");
  });

  it("moves, and another window sees it move", async () => {
    const other = new Window(line, "o");
    await other.open();
    mine.type("one");
    const [a, b] = [mine.type("a", { later: true }), mine.type("b", { later: true })];
    await settle();
    await mine.live.reorder([b, a]);
    await settle();
    expect(mine.waits).toEqual(["b", "a"]);
    expect(other.waits).toEqual(["b", "a"]);
    line.finish("One.");
    line.finish("B.");
    line.finish("A.");
    await settle();
    expect(line.got).toEqual(["one", "b", "a"]);
  });

  it("moves without putting off a message it had not heard of", async () => {
    mine.type("one");
    const [a, b] = [mine.type("a", { later: true }), mine.type("b", { later: true })];
    await settle();
    mine.type("no museums");
    await settle();
    await mine.live.reorder([b, a]); // as drawn before "no museums" was there
    await settle();
    expect(mine.waits).toEqual(["no museums", "b", "a"]);
    line.step("Reading");
    line.stepDone("Reading");
    await settle();
    expect(mine.chat).toContain("you+: no museums");
  });
});

describe("another window (ADR 0117)", () => {
  it("follows a reply it did not ask for, from its first word", async () => {
    const other = new Window(line, "o");
    await other.open();
    mine.type("hello");
    await settle();
    line.say("Hi");
    await settle();
    expect(other.chat).toEqual(["you: hello", "enzo…: Hi"]);
    line.finish("Hi there.");
    await settle();
    expect(other.chat).toEqual(["you: hello", "enzo: Hi there."]);
    expect(other.chat).toEqual(mine.chat);
  });

  it("opened in the middle of a job, it shows each step once and goes on from there", async () => {
    mine.type("hello");
    await settle();
    line.step("Reading");
    line.stepDone("Reading");
    line.say("So");
    await settle();
    const other = new Window(line, "o");
    await other.open();
    await settle();
    expect(other.chat).toEqual(["you: hello", "step: Reading", "enzo…: So"]);
    line.finish("So it is.");
    await settle();
    expect(other.chat).toEqual(["you: hello", "step: Reading", "enzo: So it is."]);
    expect(other.state.status).toBe("ready");
  });

  it("adds to the job, and takes back what this one wrote, with its words", async () => {
    const other = new Window(line, "o");
    await other.open();
    mine.type("hello");
    await settle();
    line.step("Reading");
    other.type("and tea");
    const id = mine.type("no sugar");
    await settle();
    expect(mine.waits).toEqual(["and tea", "no sugar"]);
    expect(other.waits).toEqual(["and tea", "no sugar"]);
    expect(await other.live.takeBack(id)).toMatchObject({ message: { text: "no sugar" } });
    line.stepDone("Reading");
    line.finish("Tea.");
    await settle();
    const chat = ["you: hello", "step: Reading", "you+: and tea", "enzo: Tea."];
    expect(mine.chat).toEqual(chat);
    expect(other.chat).toEqual(chat);
  });

  it("a message sent at the same moment as another window's joins that job, and shows once", async () => {
    const other = new Window(line, "o");
    await other.open();
    mine.type("hello");
    other.type("and tea"); // it has not heard that the chat is busy
    await settle();
    line.step("Reading");
    line.stepDone("Reading");
    await settle();
    await new Promise((r) => setTimeout(r, 0));
    line.finish("Tea.");
    await settle();
    expect(other.chat).toEqual(["you: hello", "step: Reading", "you+: and tea", "enzo: Tea."]);
    expect(other.state.status).toBe("ready");
  });

  it("several short replies while it looked away: the chat is read whole, none is missing", async () => {
    const other = new Window(line, "o");
    await other.open();
    for (const text of ["one", "two"]) {
      line.other(text, text);
      line.finish(`${text}!`);
    }
    await settle();
    expect(other.chat).toEqual(["you: one", "enzo: one!", "you: two", "enzo: two!"]);
  });
});

describe("nothing is lost on the way (ADR 0117)", () => {
  it("out of reach: it stays with the reason, in order, and goes when Enzo is back", async () => {
    mine.type("one");
    await settle();
    line.down = true;
    mine.type("two");
    mine.type("three");
    await settle();
    expect(mine.waits).toEqual([
      "two (Enzo can't be reached right now.)",
      "three (Enzo can't be reached right now.)",
    ]);
    line.down = false;
    await mine.live.flush({ retry: true });
    await settle();
    expect(line.waiting.map((w) => w.text)).toEqual(["two", "three"]);
    expect(mine.waits).toEqual(["two", "three"]);
  });

  it("refused: it stays with the gateway's words, and what is behind it still goes", async () => {
    mine.type("one");
    await settle();
    line.refuse = "No model can see images.";
    const id = mine.type("two");
    await settle();
    line.refuse = null;
    mine.type("three");
    await settle();
    expect(mine.waits).toEqual(["three", "two (No model can see images.)"]);
    mine.live.again(id);
    await settle();
    expect(mine.waits).toEqual(["three", "two"]);
  });

  it("refused in a free chat: it can be changed and sent again, nothing is lost", async () => {
    line.refuse = "mac can't see images.";
    const id = mine.type("what is this?");
    await settle();
    expect(mine.waits).toEqual(["what is this? (mac can't see images.)"]);
    expect([mine.chat, mine.state.status]).toEqual([[], "ready"]);
    line.refuse = null;
    expect(await mine.live.takeBack(id)).toEqual({ draft: "draft of what is this?" });
    expect(mine.waits).toEqual([]);
  });

  it("another chat on screen meanwhile: the message still goes to its own", async () => {
    let made: (id: string) => void = () => {};
    const chat = new Promise<string>((r) => {
      made = r;
    });
    const fresh = { ...(await freshChat()), conversationId: null };
    mine.live.show(fresh);
    void mine.live.send(
      { id: "x", text: "hello", images: [], later: false, draft: "" },
      () => chat,
    );
    mine.live.queue({ id: "y", text: "and more", images: [], later: false, draft: "" });
    mine.live.show({ ...fresh, conversationId: "c9" });
    made(line.chat);
    await settle();
    expect(line.sent.map((s) => s.text)).toEqual(["hello", "and more"]);
    expect(mine.chat).toEqual([]);
    expect(mine.waits).toEqual([]);
  });

  it("the connection breaks in a reply: the rest shows once Enzo answers again", async () => {
    const other = new Window(line, "o");
    await other.open();
    mine.type("hello");
    await settle();
    line.say("So");
    await settle();
    line.turn?.end(); // the stream ends without its last event
    await settle();
    line.finish("So it is.");
    await settle();
    await new Promise((r) => setTimeout(r, 150));
    expect(other.chat).toEqual(["you: hello", "enzo: So it is."]);
    expect(mine.chat).toEqual(["you: hello", "enzo: So it is."]);
    expect(mine.state.status).toBe("ready");
  });
});

const freshChat = async () => ({
  brains: [],
  brain: null,
  items: [],
  approvals: [],
  turn: null,
  held: 0,
  turns: 0,
  waiting: [],
});
