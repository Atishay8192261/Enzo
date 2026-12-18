# ADR 0102 — Home cards that come to you: patterns, connections, deadlines, automations

- **Status:** Accepted (2026-12-18, Atishay: "The scene and docs both are good"); proposed (2026-12-17), Claude, at Atishay's request: "suggest connections, pattern suggestion cards, and
  etc. … do research on that and any other features, and implement those as well."
- **Builds on:** ADR 0101 (Home is one board), 0050 (the coach notices repeated asks), 0059 (ideas), 0053 and 0085
  (the brief and its loose ends, read with no model call), 0022 (scheduled tasks), 0031 (watches), 0026 (Gmail and
  Calendar, read-only), 0029 (outside content is data).
- **Design:** `docs/design/new-look.md`, section 6 (Home).
- **Spec:** §9.4 (proactive work asks first), §10.1, §11.2 (never secrets), §12.3–12.4. No spec change.

## Context

The reference designs show more kinds of Home card than ADR 0101 covers. Besides the brief, the alerts and the panels,
there are cards that notice a habit and offer to automate it, cards that suggest connecting an account, cards that
pull a deadline out of email and offer the next step, cards for rules the user has running, and a reply action on
any card. Enzo already knows most of what these cards need: the coach finds repeated asks, the brief reads mail and
calendar without a model, and scheduled tasks and watches are the user's rules. What is missing is putting them in
front of the user, on Home, with one obvious action each.

Every card below is made in code from records Enzo already keeps or reads, with **no model call**, so it costs
nothing and outside text can never steer it. Every action either opens a chat with words already typed or goes
through an approval card that exists today. No card acts on its own.

## Decision

1. **Pattern cards** (the reference app's pattern suggestion). When the coach records a repeated ask (ADR 0050), the idea also
   keeps the days and times of the asks. If three or more fell on the same weekday, or within an hour of the same time
   of day, the card reads in two tones, "You ask for **the weekly sales numbers** on **Mondays**", with keycaps
   `Every Monday` and `Playbook`, and `×` to dismiss. `Every Monday` opens Chat with "Every Monday at 09:00: <the
   ask>" typed in, which sets up a scheduled task through its usual approval. `Playbook` opens Chat with the playbook
   offer, as today. With no routine, the card offers only `Playbook`. These cards replace the generic idea card for
   coach ideas; the user's own ideas stay in the Ideas panel.
2. **Connection cards** (the reference app's suggest connection). Enzo records, per service (Google, GitHub, a model account),
   when something the user asked for could not be done because it was not connected: a tool refused with "not
   connected", a watch or the brief that could not read. The card says what it would have done, in the user's words
   ("Connect **Google** so Enzo can read **your calendar** for the brief"), with one `Connect` keycap that opens
   Settings → Connections at that service, and `×`. One card per service; once connected or dismissed, it does not
   come back for 30 days. It sits under Set up, which keeps only the first-run steps.
3. **Deadline cards** (the reference app's proactivity cards from mail). Each time the brief is made, and at most every 3 hours
   while Enzo runs, Enzo searches Gmail read-only for mail from the last 7 days that usually carries a date to act
   on: bills and payment due, renewals and subscriptions ending, travel (flight, train, hotel, booking), invitations
   asking for a reply, and deliveries. The search words are a fixed list in code. A hit becomes a card with the
   sender, the subject as data (ADR 0029), the kind's icon, and actions:
   - `Remind me` opens Chat with "Remind me about <subject> from <sender>" typed in;
   - `Open` opens the email in Gmail in a new tab;
   - `×` dismisses it. One card per email thread; at most 5 at once, newest first.
   Nothing is sent, changed, labelled or archived. Without Gmail there are no deadline cards (a connection card says
   why), and a read error shows nothing but a log line.
4. **Card states** (the reference app's idle, working, done). An action that starts a chat turn (`Remind me`, `Every Monday`,
   `Try`) marks the card *working*: its keycap is replaced by the shimmer line. When that turn ends, the card shows a
   check and "Done" for 30 seconds and then goes away; if the turn ended waiting on an approval, it moves to Needs
   you. The state lives in the app, not on the server.
5. **The Automations panel** (the reference app's rule cards). A built-in panel lists what runs on its own: scheduled tasks,
   reminders that repeat, watches and panels, each as one line ("Every Friday 17:00 · remind me to file hours"), with
   its next time and a `•••` to cancel it (a stopped watch also offers `Turn on`, which asks again after a new dry
   run, ADR 0031). It uses the existing endpoints; there is no pause, as there is none today. This is also where a
   rule the user just made shows up, so they can see and undo it.
6. **Reply on any card.** Right-click (or long-press) any Home card for `Copy` and `Reply`. `Reply` opens Chat with
   the card quoted above the composer, and the message is sent with the card's text as context. This is the same
   quote that `Reply` on a message uses (design section 6, Chat).
7. **One place for dismissals.** Dismissed cards of every kind are kept in the same small settings file as the feed's
   seen mark (no secrets), by a key per card, so they stay gone across restarts and devices.

## Left out

- Model-written cards (the reference app classifies mail with a model; here the search words are fixed, so a card can miss a
  deadline but can never be steered by an email).
- Acting from a card without a chat: paying, replying, archiving or RSVP-ing from Home.
- Webhook-driven mail (Gmail push needs a public address; Enzo runs on the user's computer).
- A weekly "pulse" card: the Today card and the panels cover it.

## How to verify

1. Ask "what are this week's sales numbers" on three Mondays (test clock). Home shows a pattern card with
   `Every Monday`; clicking it opens Chat with the scheduled-task words typed in. Nothing is scheduled until the
   approval.
2. With Google not connected, ask for today's calendar. Home shows a connection card for Google. `Connect` opens
   Settings → Connections. Dismiss it; it stays gone after a restart.
3. With a test Gmail holding an email "Your invoice is due Jan 5", Home shows a deadline card with `Remind me`. No
   Gmail write was made (the test double records none).
4. Click `Remind me`: the card shows the shimmer, then a check, then goes away.
5. The Automations panel lists a scheduled task and a watch; cancelling the task from the panel cancels it.
6. `Reply` on a Happened card opens Chat with the card quoted; the sent message carries the quote.
