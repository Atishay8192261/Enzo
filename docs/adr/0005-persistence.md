# ADR 0005 — Persistence base: Postgres, SQLAlchemy, Alembic

- **Status:** Accepted
- **Date:** 2026-11-17 (decision 3 changed 2026-12-23)

## Decisions

| # | Decision | Why |
|---|---|---|
| 1 | Postgres 16 + pgvector is the one durable store (records now, vectors next). | §11.2 structured records, §6.3 vector memory, and later the job queue, in one transactional store. |
| 2 | SQLAlchemy 2.1 (async, asyncpg) with typed declarative models; Alembic migrations generated from them, reviewed, and auto-formatted by a post-write hook. | Typed, standard tooling. A test proves models and migrations describe the same schema; another proves upgrade → downgrade → upgrade. |
| 3 | Each save is one transaction, with the conversation row locked (`FOR UPDATE`). A turn is saved in parts, see below. | All-or-nothing saves; concurrent turns cannot collide on message order (tested with 10 concurrent saves). |
| 4 | Messages are stored as canonical `Message` JSON (JSONB), including native replay data. | Exact round-trip, so a stored conversation resumes on any brain (§6.1). |
| 5 | Approvals are records keyed by (conversation, approval id); a decision is set once and never overwritten; only decided records count. | §12.2: the approval record is what matters; a claim of past consent is not consent. |
| 6 | Unknown cost is `NULL`, never 0. | §1.3.5. |
| 7 | Tests use a real Postgres (fresh database per session, migrated with Alembic) and fail loudly when it is missing. | No mocks for the store; CI installs the same packages as local and cloud setup. |

## Evidence found while building

- Alembic's `fileConfig` disables every existing logger by default, which silenced Enzo's routing logs
  whenever migrations ran first. Fixed with `disable_existing_loggers=False` and an order-independent
  regression test that fails without the fix.

## A turn is saved as it goes (2026-12-23, #419, #433)

Before, a turn was saved once, at its end. Enzo killed in the middle lost the user's message, and an
approved step that had already run was told to the model as "Not run", so the model did it again.

1. The user's message is saved before the model is asked.
2. Right before a step's calls run, their ids go into `conversations.started_calls` (migration 0044). If that
   save fails, nothing runs.
3. The results are saved right after the step, and every save clears the mark.
4. Calls still marked when no turn runs were cut off. The next message or a resume closes them as
   `stopped`: "may have happened, check first". They never run again on the old yes.
5. A normal shutdown stops the replies being written, which saves their words. After `kill -9` the
   half-written reply is lost, the message is not.

A helper is resumed the same way (ADR 0028): a call it was running is closed, not repeated.
