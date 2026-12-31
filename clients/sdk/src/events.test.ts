import { describe, expect, it } from "vitest";
import { MalformedEventError, toAgentEvent } from "./events.ts";

describe("toAgentEvent", () => {
  it("accepts each documented event", () => {
    expect(toAgentEvent("text", '{"text":"hi"}')).toEqual({ type: "text", text: "hi" });
    expect(
      toAgentEvent(
        "approval_needed",
        '{"id":"appr_1","tool":"send_email","arguments":{"to":"bob"},"summary":"Email bob","detail":null,"privacy":["This includes a health detail: “pregnant”"]}',
      ),
    ).toEqual({
      type: "approval_needed",
      id: "appr_1",
      tool: "send_email",
      arguments: { to: "bob" },
      summary: "Email bob",
      detail: null,
      privacy: ["This includes a health detail: “pregnant”"],
    });
    expect(
      toAgentEvent(
        "done",
        '{"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"gpt-sol","model":"gpt-6.2-sol","failure":null,"plan":false,"usage":{}}',
      ),
    ).toMatchObject({ type: "done", cost_usd: null, brain: "gpt-sol", model: "gpt-6.2-sol" });
    expect(
      toAgentEvent(
        "done",
        '{"stop":"final_answer","text":"ok","steps":1,"cost_usd":0,"brain":"gpt-sol","model":"m","failure":null,"plan":true,"usage":{}}',
      ),
    ).toMatchObject({ type: "done", plan: true });
    expect(() =>
      toAgentEvent(
        "done",
        '{"stop":"final_answer","text":"ok","steps":1,"cost_usd":0,"brain":"b","model":"m","failure":null,"plan":"yes"}',
      ),
    ).toThrow("malformed done event");
    // a done event from an older gateway (no brain/model) is malformed, not silently partial
    expect(() =>
      toAgentEvent("done", '{"stop":"final_answer","text":"ok","steps":1,"cost_usd":null}'),
    ).toThrow("malformed done event");
  });

  it("carries the files a reply made (ADR 0038)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    const file = {
      path: "notes/plan.md",
      name: "plan.md",
      location: "~/Enzo/notes/plan.md",
      bytes: 12,
      media_type: "text/markdown",
    };
    expect(toAgentEvent("done", `{${base},"files":${JSON.stringify([file])}}`)).toMatchObject({
      files: [file],
    });
    expect(toAgentEvent("done", `{${base}}`)).not.toHaveProperty("files");
    expect(() => toAgentEvent("done", `{${base},"files":"plan.md"}`)).toThrow(
      "malformed done event",
    );
    expect(() => toAgentEvent("done", `{${base},"files":[{"path":"plan.md"}]}`)).toThrow(
      "malformed done event",
    );
  });

  it("carries the cards a reply showed, every item field plain text (ADR 0042)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    const card = { kind: "list", title: "Pack", items: [{ title: "Passport", detail: null }] };
    expect(toAgentEvent("done", `{${base},"cards":${JSON.stringify([card])}}`)).toMatchObject({
      cards: [card],
    });
    for (const bad of [
      '"cards":{}',
      '"cards":[{"kind":"list","title":"x"}]',
      '"cards":[{"kind":"list","title":"x","items":[{"title":"a","source":{"href":"x"}}]}]',
      '"cards":[{"kind":"list","title":"x","items":[{"detail":"no title"}]}]',
    ]) {
      expect(() => toAgentEvent("done", `{${base},${bad}}`)).toThrow("malformed done event");
    }
  });

  it("carries the prices nothing Enzo read, as plain words (ADR 0079)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    expect(toAgentEvent("done", `{${base},"unchecked":["£59"]}`)).toMatchObject({
      unchecked: ["£59"],
    });
    for (const bad of ['"unchecked":"£59"', '"unchecked":[59]', '"unchecked":[{"p":1}]']) {
      expect(() => toAgentEvent("done", `{${base},${bad}}`)).toThrow("malformed done event");
    }
  });

  it("carries where unkept results came from, https links only (ADR 0080)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    const source =
      '{"service":"Google Maps","title":"Blue Bottle","url":"https://maps.google.com/?cid=1"}';
    expect(toAgentEvent("done", `{${base},"sources":[${source}]}`)).toMatchObject({
      sources: [
        { service: "Google Maps", title: "Blue Bottle", url: "https://maps.google.com/?cid=1" },
      ],
    });
    for (const bad of [
      '"sources":"x"',
      '"sources":[{"service":"Google Maps","title":"A"}]',
      '"sources":[{"service":"Google Maps","title":"A","url":"javascript:alert(1)"}]',
      '"sources":[{"service":"Google Maps","title":"A","url":"http://maps.google.com"}]',
    ]) {
      expect(() => toAgentEvent("done", `{${base},${bad}}`)).toThrow("malformed done event");
    }
  });

  it("carries what Enzo used for the reply, never a malformed list (ADR 0084)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    const used = '{"memories":["Likes oolong",null],"chats":["Trip to Lisbon"]}';
    expect(toAgentEvent("done", `{${base},"used":${used}}`)).toMatchObject({
      used: { memories: ["Likes oolong", null], chats: ["Trip to Lisbon"] },
    });
    expect(toAgentEvent("done", `{${base},"used":null}`)).toMatchObject({ used: null });
    for (const bad of ['"used":"x"', '"used":{"memories":[1],"chats":[]}', '"used":{"chats":[]}']) {
      expect(() => toAgentEvent("done", `{${base},${bad}}`)).toThrow("malformed done event");
    }
  });

  it("carries how full the chat now is, or null, never a malformed figure (EZ-12)", () => {
    const base =
      '"stop":"final_answer","text":"ok","steps":1,"cost_usd":null,"brain":"b","model":"m","failure":null,"plan":false,"usage":{}';
    const context = {
      brain: "b",
      tokens: 900,
      percent: 9,
      compact_at: 10_000,
      limit: 12_000,
      instructions: 600,
      recalled: 50,
      chat: 250,
      summary: 0,
    };
    expect(toAgentEvent("done", `{${base},"context":${JSON.stringify(context)}}`)).toMatchObject({
      context,
    });
    expect(toAgentEvent("done", `{${base},"context":null}`)).toMatchObject({ context: null });
    for (const bad of ['"context":{}', '"context":{"brain":"b","percent":"9"}', '"context":7']) {
      expect(() => toAgentEvent("done", `{${base},${bad}}`)).toThrow("malformed done event");
    }
  });

  it("carries each step in plain words (#40)", () => {
    expect(
      toAgentEvent("tool_started", '{"id":"c1","tool":"read_file","label":"Reading plan.md"}'),
    ).toEqual({ type: "tool_started", id: "c1", tool: "read_file", label: "Reading plan.md" });
    expect(
      toAgentEvent(
        "tool_finished",
        '{"id":"c1","tool":"read_file","label":"Reading plan.md","status":"ok","latency_ms":3}',
      ),
    ).toMatchObject({ type: "tool_finished", label: "Reading plan.md", status: "ok" });
    // without its words the chat could only show the tool's name, which people never see
    expect(() => toAgentEvent("tool_started", '{"id":"c1","tool":"read_file"}')).toThrow(
      "malformed tool_started event",
    );
  });

  it("says that no AI answers and Enzo goes on by itself (ADR 0139)", () => {
    const text = "The AI isn't answering.";
    expect(toAgentEvent("ai_away", JSON.stringify({ text }))).toEqual({ type: "ai_away", text });
  });

  it("says when older messages were summarized (spec §5.2)", () => {
    expect(
      toAgentEvent("compacted", '{"text":"Older messages were summarized.","turns":12,"ok":true}'),
    ).toEqual({ type: "compacted", text: "Older messages were summarized.", turns: 12, ok: true });
    expect(() => toAgentEvent("compacted", '{"text":"x","turns":"12","ok":true}')).toThrow(
      "malformed compacted event",
    );
  });

  it("says where Enzo is using the browser, and when it closed (ADR 0027)", () => {
    expect(toAgentEvent("browser", '{"site":"shop.example"}')).toEqual({
      type: "browser",
      site: "shop.example",
    });
    expect(toAgentEvent("browser", '{"site":null}')).toEqual({ type: "browser", site: null });
    expect(() => toAgentEvent("browser", '{"site":3}')).toThrow("malformed browser event");
  });

  it("says which app Enzo is using on the computer, and when it stopped (ADR 0035)", () => {
    expect(toAgentEvent("computer", JSON.stringify({ app: "Mail" }))).toEqual({
      type: "computer",
      app: "Mail",
    });
    expect(toAgentEvent("computer", JSON.stringify({ app: null }))).toEqual({
      type: "computer",
      app: null,
    });
    expect(() => toAgentEvent("computer", "{}")).toThrow("malformed computer event");
  });

  it("skips events this client does not know (forward compatible)", () => {
    expect(toAgentEvent("future_event", "{}")).toBeUndefined();
  });

  it("fails loudly on malformed data instead of rendering garbage", () => {
    expect(() => toAgentEvent("text", "not json")).toThrow(MalformedEventError);
    expect(() => toAgentEvent("text", '{"text":5}')).toThrow(MalformedEventError);
    expect(() => toAgentEvent("approval_needed", '{"id":"a","tool":"t","arguments":[]}')).toThrow(
      MalformedEventError,
    );
    // A card's private-detail lines are strings, or the event is refused (ADR 0029).
    const card = '{"id":"a","tool":"t","arguments":{},"summary":null,"detail":null,"privacy":';
    for (const bad of ['"x"', "[1]", "null"]) {
      expect(() => toAgentEvent("approval_needed", `${card}${bad}}`)).toThrow(MalformedEventError);
    }
  });
});
