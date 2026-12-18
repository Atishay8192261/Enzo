# Hark workflow research for Enzo

The supplied Hark UX blueprint and engineering report describe a calm starting view, a conversation that makes background work visible, and projects that keep long-running tasks easy to find. Enzo will use those interaction goals with its own layout, typography, colors, language, and existing gateway.

## Web workspace

- Home shows a date, the prompt composer, and direct access to projects, running work, and the activity feed. Show briefs, upcoming tasks, and approvals only when useful data is available.
- Keep chat history, attachments, drafts, keyboard shortcuts, temporary chats, and the transcript available. Give active work and approvals a place beside the conversation on wide screens and in the activity or chat views on narrow screens.
- Use warm paper and forest green for the light appearance and charcoal and sage for dark. Follow the device setting by default. Keep the existing theme and typeface choices available.
- Keep access to model accounts explicit. Show connection status and introduce a connector when a task needs it. Use Enzo’s existing sign-in, consent, and vault flows.

## Gateway and client contracts

- The Home view currently reads the feed and fetches a complete conversation for each possible approval. Expose a read-only way to mark feed items that still have a pending approval. Use the conversation endpoint’s definition of a pending approval, preserve the historical feed, and return no approval arguments. The client can use its current lookup on older gateways.
- Use Enzo’s existing event stream, reconnect handling, and server-authoritative approval state. Chat drafts, focus, open panels, and appearance remain client state.
- Extend the existing card and project surfaces with typed data. A browser progress preview needs its own design for user access, redaction, and lifecycle before implementation. The first workspace change uses existing tool summaries and actions.

## Verification

Use fake accounts, scripted events, and temporary fixture data. Verify keyboard navigation, narrow and wide layouts, light and dark contrast, sign-in recovery, queued edits, and the transitions between waiting, approved, and completed work. Confirm that opening Home does not send a message or call a model.

The Hark reports also discuss messaging infrastructure, payment issuance, and generated panels. Those ideas require their own product decisions and are outside this workspace change.

## Source material

The research agent's reports are kept as written in [`raw/`](raw/): the UX blueprint, the engineering report, and the index of 54 key screenshots. The screenshots are in [`screenshots/`](screenshots/). Two captures that showed account details are left out. Use them to compare Enzo's UI with Hark's; they are not a spec.
