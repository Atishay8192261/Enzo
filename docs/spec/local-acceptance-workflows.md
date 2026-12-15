# Local acceptance workflows

This companion to [ENZO_SPEC.md](ENZO_SPEC.md) defines practical acceptance tests for §§10.3–10.4, 12.3, and 13.2–13.3. Run the same scenario before and after a change, with a local Enzo installation and a dedicated test workspace. Use synthetic notes, separate test accounts where possible, and recorded inputs so the run can be repeated.

## Launch checklist from notes

Pipe synthetic meeting notes into `enzo ask --json`. Ask Enzo for a Word checklist with two named owners, their deadlines, and a release gate. The script receives a file entry in the same result as the reply. Download the file through the gateway and open the chat in the web app. The file on that reply and the downloaded bytes must match. Check the document itself for the owners, dates, and gate. The next reply in that chat must have an empty `files` list if it creates no file.

## Proposed next workflows

| Workflow | What a user can do | Acceptance test |
| --- | --- | --- |
| Release readiness report | Ask Enzo to turn local build and test evidence into a dated report with links to the exact commit and issues. | Give it a fixture repo with one passing check, one failed check, and one missing result. The report cites each result and records the missing one as unknown. Reopen the report after restarting Enzo. |
| Follow-up from a meeting | Turn meeting notes into a checklist of owners and dates, then ask Enzo to draft a follow-up. | Give it one explicit and one missing deadline. The checklist preserves the first and flags the second. A draft is visible for review. Sending needs approval for the exact recipient and body. |
| Scheduled review with handoff | Schedule a weekly review of existing goals and ask Enzo to deliver the report in the same chat. | Put the laptop to sleep across one due time. On wake, the run delivers one report, marks it late, and reuses the chat. If a step needs approval, the card names the exact action and remains available after restarting. |

For each run, record the Enzo commit, client, provider and model, latency, billing type, and expected versus observed outcome. Verify saved files and approval state through the app or gateway. A reply that only claims completion is insufficient evidence.
