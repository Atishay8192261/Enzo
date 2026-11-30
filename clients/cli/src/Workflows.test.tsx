import { describe, expect, it, mock } from "bun:test";
import type { GatewayEvent, StoredMessage, Workflow, WorkflowNotice } from "@enzo/sdk";
import { act } from "react";
import { stepLine, workflowRunLine } from "./commands.ts";
import {
  CONVERSATION,
  enter,
  fakeClient,
  quiet,
  runOf,
  screen,
  stepOf,
  until,
} from "./testing.tsx";

const COMPARE: Workflow = {
  name: "compare-products",
  title: "Compare products",
  about: "Reads each product page you give it, then compares them side by side.",
  version: 1,
  fingerprint: "866ef7808edfc559",
  inputs: [
    { name: "pages", about: "the product pages", many: true, required: true, default: null },
    { name: "wants", about: "what matters", many: false, required: false, default: "none" },
  ],
  steps: [
    { name: "read", title: "Read {item}", each: "pages" },
    { name: "compare", title: "Compare them", each: null },
  ],
  needs: null,
  usage: "/run compare-products <pages> ; [wants]",
};

const brief: StoredMessage = {
  role: "user",
  origin: "brief",
  parts: [
    { type: "text", text: "Read the product page at https://a.example/kettle" },
    { type: "text", text: "[sent …] This chat is one step of a workflow Enzo runs" },
  ],
};

describe("workflows in the terminal (spec §9.6)", () => {
  it("/workflows lists each plan, how to start it, and the latest runs", async () => {
    const client = fakeClient({
      workflows: async () => [
        COMPARE,
        {
          ...COMPARE,
          name: "inbox-digest",
          title: "Inbox digest",
          usage: "/run inbox-digest [period]",
          needs: "“Inbox digest” reads your Gmail: connect it first (/login google read).",
        },
      ],
      workflowRuns: async () => [runOf(3, { status: "done", steps_done: 3 })],
    });
    await using s = await screen(client, { height: 40 });
    await enter(s, "/workflows");
    const shown = await until(s, "Latest runs");
    expect(shown).toContain("Compare products (version 1)");
    expect(shown).toContain("/run compare-products <pages> ; [wants]");
    expect(shown).toContain("connect it first (/login google read)");
    expect(shown).toContain("#3 Compare products · finished · 3 of 3 steps · $0.02");
    expect(shown).not.toContain("read_page"); // never a tool's name (spec §10.3)
  });

  it("/run starts one in the chat on screen, its inputs on one line", async () => {
    const startWorkflow = mock(async () => runOf(4, { conversation_id: "c1" }));
    const client = fakeClient({ startWorkflow, conversation: async () => CONVERSATION });
    await using s = await screen(client, { start: "last" });
    await enter(s, "/run compare-products https://a.example/kettle https://b.example ; quiet");
    await until(s, "Started “Compare products” (run #4): 3 steps.");
    expect(startWorkflow).toHaveBeenCalledWith("compare-products", {
      text: "https://a.example/kettle https://b.example ; quiet",
      conversationId: "c1",
    });
  });

  it("/run from a fresh screen opens the run's own chat, and says why one cannot start", async () => {
    const opened = mock(async (id: string) => ({
      ...CONVERSATION,
      id,
      title: "Workflow: Compare products",
    }));
    let tries = 0;
    const client = fakeClient({
      startWorkflow: mock(async () => {
        tries += 1;
        if (tries === 2) throw new Error("“Inbox digest” reads your Gmail: connect it first.");
        return runOf(5, { conversation_id: "w5" });
      }),
      conversation: opened,
      conversationWorkflows: async (id: string): Promise<WorkflowNotice[]> =>
        id === "w5"
          ? [
              {
                run: 5,
                kind: "done",
                text: "Workflow “Compare products” (run #5) finished after 3 steps.",
                result: "**B** is the one to buy.",
                after: 0,
                at: "2026-11-30T10:00:00Z",
              },
            ]
          : [],
    });
    await using s = await screen(client);
    await enter(s, "/run compare-products https://a.example");
    const chat = await until(s, "B is the one to buy.");
    expect(chat).toContain("Workflow “Compare products” (run #5) finished after 3 steps.");
    expect(chat).toContain("workflow run #5"); // the result's own line says where it came from
    expect(opened).toHaveBeenCalledWith("w5");
    await enter(s, "/run inbox-digest");
    await until(s, "reads your Gmail: connect it first.");
  });

  it("/runs shows a run's steps with each one's agent and what it used, and opens its chat", async () => {
    const opened = mock(async (id: string) => ({ ...CONVERSATION, id }));
    const workflowRun = mock(async (id: number) => ({
      ...runOf(id),
      plan_steps: COMPARE.steps,
      step_runs: [
        stepOf(0),
        stepOf(0, {
          id: 12,
          item_index: 1,
          title: "Read b.example/kettle",
          chat_id: "s1",
          status: "waiting",
          waiting: "Open a page on b.example",
        }),
        stepOf(1, {
          title: "Compare them",
          status: "pending",
          chat_id: null,
          models: [],
          calls: 0,
          tool_calls: 0,
          input_tokens: 0,
          output_tokens: 0,
          ms: null,
        }),
      ],
    }));
    const client = fakeClient({
      workflowRuns: async () => [
        runOf(3),
        runOf(2, { status: "done", title: "Check my pull requests" }),
      ],
      workflowRun,
      conversation: opened,
      messages: async (id) => (id === "s0" ? [brief] : []),
    });
    await using s = await screen(client, { height: 40, width: 150 });
    await enter(s, "/runs");
    const runs = await until(s, "#3 Compare products");
    expect(runs).toContain("working · 1 of 3 steps · $0.02");
    expect(runs).toContain("#2 Check my pull requests");
    await act(async () => s.mockInput.pressEnter());
    const steps = await until(s, "Steps: open one's chat");
    expect(workflowRun).toHaveBeenCalledWith(3);
    expect(steps).toContain("1.1. Read a.example/kettle  done · 3.4s");
    expect(steps).toContain("1.2. Read b.example/kettle  waits for your approval: Open a page");
    expect(steps).toContain("2. Compare them             not started");
    // Under the list, every step in full: its agent, what it used, what it gave back.
    await act(async () => s.mockInput.pressKey("ESCAPE"));
    const card = await until(s, "by gpt-6.2-mini · 1 tool step · 1,388 tokens · $0.01 · 3.4s");
    expect(card).toContain("Compare products · run #3 · version 1 · working · 1 of 3 steps");
    expect(card).toContain("1.1. Read a.example/kettle: done · 3.4s");
    expect(card).toContain("“Name: Steel kettle”");
    expect(card).toContain("2. Compare them: not started");
    await enter(s, "/runsteps 3");
    await until(s, "Steps: open one's chat");
    await act(async () => s.mockInput.pressEnter());
    const chat = await until(
      s,
      "Helper's brief: Read the product page at https://a.example/kettle",
    );
    expect(opened).toHaveBeenCalledWith("s0");
    expect(chat).not.toContain("This chat is one step"); // the brain's note stays out of sight
  });

  it("/workflows stop stops the run picked", async () => {
    const stopWorkflowRun = mock(async (id: number) => ({
      stopped: true,
      run: runOf(id, { status: "stopped" }),
    }));
    const client = fakeClient({
      workflowRuns: async () => [runOf(3), runOf(2, { status: "done" })],
      stopWorkflowRun,
    });
    await using s = await screen(client);
    await enter(s, "/workflows stop");
    const list = await until(s, "Stop which workflow run?");
    expect(list).not.toContain("#2"); // only runs at work can be stopped
    await act(async () => s.mockInput.pressEnter());
    await until(s, "Stopped workflow run #3 “Compare products”. Its steps stopped.");
    expect(stopWorkflowRun).toHaveBeenCalledWith(3);
  });

  it("says so when there are none, and a run's news shows in the chat on screen", async () => {
    const event: GatewayEvent = {
      kind: "workflow",
      run: 7,
      workflow: "check-my-prs",
      title: "Check my pull requests",
      status: "waiting",
      words: "Workflow “Check my pull requests” (run #7) waits for your approval.",
      result: null,
      conversation_id: "elsewhere",
    };
    const client = fakeClient({
      events: async function* (signal?: AbortSignal) {
        await new Promise((r) => setTimeout(r, 200));
        yield event;
        yield* quiet(signal);
      },
    });
    await using s = await screen(client);
    await enter(s, "/runs");
    await until(s, "No workflow runs yet.");
    await enter(s, "/workflows stop");
    await until(s, "No workflow is running now.");
    await until(s, "(run #7) waits for your approval.");
  });

  it("words a run and a step in one line each", () => {
    expect(workflowRunLine(runOf(1, { cost_usd: null }))).toBe(
      "working · 1 of 3 steps · cost unknown",
    );
    expect(workflowRunLine(runOf(1, { plan: true }))).toBe("working · 1 of 3 steps · ChatGPT plan");
    expect(
      stepLine(
        stepOf(0, {
          status: "skipped",
          models: [],
          calls: 0,
          tool_calls: 0,
          input_tokens: 0,
          output_tokens: 0,
          ms: null,
        }),
      ),
    ).toBe("skipped");
  });
});
