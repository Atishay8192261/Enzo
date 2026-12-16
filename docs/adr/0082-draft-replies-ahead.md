# ADR 0082 — Draft replies ahead: reply drafts in Gmail each morning, never sent

- **Status** — Accepted. Atishay decided on 2026-12-16 that it is **off by default**: the user turns it on (EZ-17).
- **Spec** — §8 (proactive work), §12.3 (approval gating), §12.4 (outside content is data), §12.5 (privacy check).
- **Amends** — ADR 0053 (the daily brief makes no model call; drafting is a separate run after it).
- **Builds on** — ADR 0026 (Gmail), 0032 (workflows: a step may use only its own tools), 0029 (outbound check),
  0050 (the settings folder is out of Enzo's reach), 0055 (spending).

## Context

Agents like Gemini Spark and Lindy flag the emails that need an answer and draft the replies before the user asks.
Enzo's brief already reads unread mail, but in code, with no model call (ADR 0053), so nothing it reads can steer
anything. Writing a reply needs a model. The model has to read the email, and the email may try to steer it. Saving
a draft writes to the user's account. Sending is out of the question.

## Decisions

1. **Off until the user turns it on, with one approval card.** Atishay chose off by default. It can be turned on in
   two ways:
   - by asking Enzo, which calls `set_draft_replies(on=true)`: turning it on always shows the card;
   - by typing `/brief drafts on` in the terminal (or `PUT /brief/drafts`), the user's own explicit action.

   The card names exactly what happens: "Each morning after your brief, read your unread email from the last day and
   save reply drafts for up to 3 that need your answer, in Gmail Drafts. Nothing is ever sent. It uses one model run
   each morning." Turning it off never asks. The choice is kept in `~/.config/enzo/brief.json` (`{"drafts": true}`,
   with the drafts saved in the last three days, for the daily cap): the settings folder is out of reach of Enzo's
   own file tools (ADR 0050), so no email can turn it on. A file Enzo cannot read means off. Backups include the
   file. `PUT /brief/drafts` takes a strict JSON boolean: `"yes"` is refused, never read as true. A temporary chat
   cannot turn it on (ADR 0065).
2. **It rides the daily brief.** When a brief is delivered and drafts are on, Enzo starts the built-in workflow
   `draft-replies` in the brief's chat. With no daily brief set, the reply to turning it on says so. The brief stays
   code-only and free (ADR 0053); the drafting run's model calls are recorded with the workflow's helper chats, so
   `/usage` and spending limits count them (ADR 0055).
3. **Two steps, each with only its own tools (ADR 0032):**
   - **find** (`gmail_search_threads`, `gmail_get_thread`; at most 12 model steps): reads `is:unread in:inbox
     newer_than:1d`. It picks at most 3 emails that need the user personally to answer (a question, a request, an
     invitation, a date to agree). It leaves out newsletters, notifications, receipts, no-reply senders and threads
     whose newest message is the user's own. For each pick it notes the message id, who it is from and what to answer.
   - **draft** (`save_reply_draft` only; at most 8 model steps): writes each reply in the user's voice, short, and
     commits to nothing the user has not said (it asks instead of agreeing to a date, an amount or a deal). It saves
     each reply with the tool. It cannot read anything else, send anything or call any other Gmail tool.
4. **`save_reply_draft(message_id, body)` pins everything but the words.** Before it runs (its `prepare` step), it
   reads that message itself (`gmail_get_message`, MINIMAL) and refuses unless the message:
   - carries `UNREAD` and `INBOX` and not `SENT`;
   - is at most 2 days old (its date in ISO 8601 or as an email header writes it; no readable date is refused);
   - has a sender address that is not a no-reply one (`no-reply`, `noreply`, `do-not-reply`, `mailer-daemon`).

   It then pins the recipient to that message's sender, the subject to "Re: " plus its subject, and
   `replyToMessageId` to it. So an email can choose only which recent unread email gets a draft and what the draft
   says, never where a draft is addressed. A subject that already starts with "Re:" keeps it. It saves through
   Gmail's `create_draft`, which never sends. It saves at most 3 drafts in any 24 hours and refuses a second draft
   for the same message. Saving reads the message again, so a card's yes never covers an email that changed since
   (read by then, or archived).
   - **Approval:** while drafting is on, it saves without a card, because the user approved exactly this. While
     drafting is off, every call asks like `gmail_create_draft`.
   - **Privacy:** the outbound privacy check reads the body (ADR 0029). A draft is not sent, but it sits in a third
     party's account.
5. **Never sends: a test proves it.** Against the fake Google server, a run creates drafts only for the chosen
   messages and calls `send_message`, `reply` and `forward` zero times.
6. **What the user sees:** the brief's chat shows the workflow's start and its result. The result is written in code
   from the drafts really saved during the run (a workflow finisher, as deep-research's is), never from the model's
   own account: a line per draft, "Draft ready in Gmail: Re: Lunch on Friday? (to bob@example.com)", then "Nothing
   was sent: open Gmail Drafts to send or change them."; or "No email needed an answer: no reply drafts were saved."
   The feed and a notification follow, as for any workflow. A brief that failed starts no drafting, and a drafting
   run that fails to start never undoes the brief. `/brief drafts` shows whether it is on and what it needs. Without Gmail
   read and drafts access, turning it on says to connect Google with full access first (`/login google`).

## Not built

- **Drafting without a brief, or at its own time:** it rides the brief so there is one morning routine to set.
- **Learning the user's style from sent mail:** later, if drafts sound wrong. The user's About you and persona apply
  as in any turn.
- **A web toggle:** web users ask Enzo, which shows the card. A switch in Look can come with the web brief settings.
