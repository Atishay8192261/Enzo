# ADR 0059 — Ideas and the main chat

- **Status:** Accepted (2026-12-05, Atishay: "build this — Ideas … plus the pinned main chat"; Claude decides what Ideas holds).
- **Spec:** §10.2 (one main chat plus side chats), §6.4 (goals and tracked items stay what they are), §11.2 (no secrets
  kept), §12.2 (Enzo suggests, the user decides).
- **Builds on:** ADR 0018 (fresh starts, `/chats`), ADR 0040 (toolboxes), ADR 0050 (the playbook coach).

## Context

Muse-style personal agents have a place for "things I might do some day" and one long-running chat. Enzo had goals
(with targets), reminders (with dates) and tracked items (things to follow up), but nowhere for an open-ended idea,
and every `enzo` start opens a fresh chat, so there was no single place to come back to. The coach (ADR 0050) offered
a playbook once, in a note on the next reply; if the user missed it, it was gone.

## Decisions

1. **Ideas hold two kinds of things, side by side:**
   - **the user's own someday ideas**: something to try, read, buy, make or do, with no date (that is a reminder) and
     no target (that is a goal). Kept from "idea: …" in any chat (`keep_idea`, `mine=true`) or typed into the view;
   - **Enzo's suggestions, each with why**: a playbook the coach noticed (kept by the coach itself) or something
     specific Enzo noticed while working (`keep_idea`, `mine=false`, a reason required).
2. **An idea is open until the user starts it or dismisses it.** Start opens a new chat with the idea in the message
   box, unsent, so the user can add to it, and only then marks it started: if the chat cannot be made, the idea stays
   open with a "try again". In the terminal, the idea and its reason are shown whole before Start or Dismiss. Dismissed suggestions are remembered: the coach never
   suggests a playbook for an ask like one it already suggested (open, started or dismissed).
3. **Rules live in `enzo.ideas.Ideas`, not in the prompt:** one plain line, at most 300 characters (the reason too);
   anything the memory guard calls a secret is refused, in the text, the reason and the ask kept behind a suggestion
   (the coach then makes no offer, and never stops the message it runs before); the same open idea (any letter case) is returned instead of
   kept twice; the chat it came from is linked while that chat exists (`ON DELETE SET NULL`). Keeping an idea never
   asks: it is the user's own note, sent nowhere.
4. **Tools** are a toolbox ("ideas": `keep_idea`, `list_ideas`, `close_idea`), loaded when needed. **Routes:**
   `GET /ideas?which=open|closed`, `POST /ideas {text}` (201; 422 with the reason), `PATCH /ideas/{id} {status}`
   (`started` | `dismissed`; 404 for an unknown id). Closed ideas list the newest 50.
5. **One main chat** (`conversations.pinned`, a partial unique index over pinned chats not in the trash, migration 0028):
   `POST /conversations/main` returns it, making "Main chat" the first time (a concurrent first call loses the
   unique-index race and reads the winner); `PUT /conversations/{id}/pin` makes another chat the main one (the old one
   stays an ordinary chat). The apps' chat list shows the main chat first, even before its first message; the chat
   tools (`list_chats`, `read_chat`) keep plain recency. Trashing it frees
   the place; the next `/main` makes a new one.
6. **Fresh starts stay** (ADR 0018): `enzo` still opens a new chat; the main chat is one command or click away.
7. **Apps.** Terminal: `/main`, `/pin`, `/ideas` (pick one: Start or Dismiss, with Enzo's reason), `/ideas add …`,
   `/ideas done`; `/chats` marks the main chat with ★. Web: "Main" and "Ideas" in the top bar; the Ideas panel keeps a
   typed idea and starts or dismisses each one.

## Consequences

- A missed playbook offer waits in Ideas instead of disappearing, and a dismissed one never comes back.
- Ideas are not goals: no progress, no evidence, no check-ins. Starting one is the user's decision, in a chat.
- Verified: `tests/ideas/test_ideas.py`, `tests/gateway/test_ideas_and_main.py` (including the concurrent first
  `/main`), the coach and wiring tests, terminal `Ideas.test.tsx` and web `Surfaces.test.tsx`; each store rule
  mutated and caught. Live with a mock model: "idea: …" kept an idea through the real loop; three similar asks gave a
  playbook suggestion; dismissed, a fourth ask did not bring it back; in Chromium the panel kept "Read Dune" and Start
  opened a new chat with the idea in the box; the Main button opened the main chat; in a real terminal `/pin`,
  `/ideas`, Start, `/main`, `/ideas add`, `/ideas done` and the ★ in `/chats` all worked.
