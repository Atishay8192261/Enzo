import { describe, expect, it, mock } from "bun:test";
import type { Person, TrackedItem } from "@enzo/sdk";
import { enter, fakeClient, screen, until } from "./testing.tsx";

const JACKET: TrackedItem = {
  id: 4,
  title: "Sam has my blue jacket",
  kind: "lent",
  what: "lent to Sam",
  status: "open",
  due_on: "2026-12-05",
  due: "Sat 5 Dec 2026",
  remains: "Sam to return it",
  folder: null,
  person_id: 2,
  person: "Sam",
  created_at: "2026-11-28T10:00:00Z",
  closed_at: null,
  chat: "Chat",
  closing: null,
};
const PRIYA: Person = {
  id: 1,
  name: "Priya",
  aliases: ["Pri"],
  relation: "sister",
  birthday: "14 March",
  facts: [
    {
      id: 5,
      kind: "relation",
      line: "Relation: sister",
      text: "sister",
      said_by: "user",
      happened_on: null,
      learned_at: "2026-11-20T10:00:00Z",
      chat: "Gift ideas",
      conversation_id: "c1",
      source: "you said, 20 Nov 2026, in “Gift ideas”",
    },
    {
      id: 6,
      kind: "food",
      line: "Food: pescatarian",
      text: "pescatarian",
      said_by: "user",
      happened_on: null,
      learned_at: "2026-11-28T10:00:00Z",
      chat: null,
      conversation_id: null,
      source: "edited by hand in People.md, 28 Nov 2026",
    },
  ],
  ties: ["Priya is Sam's sister"],
  links: [
    {
      kind: "reminder",
      id: 7,
      text: "It's Priya's birthday today (14 March)",
      status: "every year on 14 Mar at 09:00",
      next: "Sun 14 Mar 09:00",
    },
  ],
  tracked: [],
  created_at: "2026-11-20T10:00:00Z",
  chat: "Gift ideas",
  added_by_hand: false,
};
const SAM: Person = {
  ...PRIYA,
  id: 2,
  name: "Sam",
  aliases: [],
  relation: "manager",
  birthday: null,
  facts: [],
  ties: ["Priya is Sam's sister"],
  links: [],
  tracked: [JACKET],
};

describe("/people (ADR 0036)", () => {
  it("lists everyone and opens one by name with each fact's source", async () => {
    const person = mock(async (_id: number) => PRIYA);
    const people = mock(async () => ({ people: [PRIYA, SAM], file: "~/Enzo/People.md" }));
    await using s = await screen(fakeClient({ people, person }), { height: 50 });
    await enter(s, "/people");
    const list = await until(s, "People in your life");
    expect(list).toContain("• Priya (your sister) · #1");
    expect(list).toContain("also Pri · birthday 14 March · 2 facts");
    expect(list).toContain("• Sam (your manager) · #2");
    expect(list).toContain("0 facts · 1 tracked");
    await enter(s, "/people pri");
    const one = await until(s, "Food: pescatarian");
    expect(person).toHaveBeenCalledWith(1);
    expect(one).toContain("Priya (your sister) · #1");
    expect(one).toContain("edited by hand in People.md, 28 Nov 2026 · #6");
    expect(one).toContain("Priya is Sam's sister");
    expect(one).toContain("Reminder: It's Priya's birthday today (14 March)");
  });

  it("says when no one matches, and how to start", async () => {
    await using s = await screen(fakeClient({}), { height: 40 });
    await enter(s, "/people");
    await until(s, "Enzo knows no one in your life yet.");
    await enter(s, "/people Dev");
    await until(s, "Enzo knows no one called Dev.");
  });
});

describe("/tracked (spec §6.4)", () => {
  it("lists open items with who, when and what remains, and settled ones with why", async () => {
    const tracked = mock(async (which?: "open" | "closed") =>
      which === "closed"
        ? [
            {
              ...JACKET,
              status: "done" as const,
              closing: "you confirmed, 28 Nov 2026: Sam returned the blue jacket",
            },
          ]
        : [JACKET],
    );
    await using s = await screen(fakeClient({ tracked }), { height: 40 });
    await enter(s, "/tracked");
    const open = await until(s, "What you're keeping track of");
    expect(open).toContain("• Sam has my blue jacket · #4");
    expect(open).toContain("lent to Sam · due Sat 5 Dec 2026 · Sam to return it");
    await enter(s, "/tracked done");
    await until(s, "you confirmed, 28 Nov 2026: Sam returned the blue jacket");
    expect(tracked).toHaveBeenCalledWith("closed");
  });

  it("explains how to track something when nothing is", async () => {
    await using s = await screen(fakeClient({}), { height: 40 });
    await enter(s, "/tracked");
    await until(s, "Nothing tracked.");
  });
});
