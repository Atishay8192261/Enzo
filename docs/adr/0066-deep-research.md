# ADR 0066 — Deep research: a cited report

- **Status:** Accepted (2026-12-07). EZ-06 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0065 there; renumbered on landing).
- **Spec:** §7.2.3 (skills), §9.5 (helpers), §9.6 (workflows), §10.3 (citations), §12.2/§12.4 (untrusted content).
- **Builds on:** ADR 0028 (helpers), ADR 0032 (workflows), ADR 0042 (Library, citations), ADR 0060 (`/name` runs a
  playbook).

## Context

Deep research (ChatGPT, Gemini, Perplexity; open source: GPT Researcher, Open Deep Research, STORM) is the most used
"agent" feature in consumer assistants. Enzo had every piece (web search, page reading with citations, helpers,
workflows, the Library) but not the flow. The weak spot of every such tool is the same: a report that cites a page
nobody read, or one that does not say what it claims.

## Decisions

1. **A built-in workflow, `deep-research`** (`enzo.workflows.builtin`), not a new engine. Inputs: the topic, and 2 to 5
   questions the chat's brain writes from the user's ask. Steps: `research` fans out over the questions (one helper
   each, up to 4 at once, only `web_search` and `read_page`, at most 6 pages (4 before version 2), notes with a link per fact), then `write`
   (no tools) turns the fenced notes into a report of a fixed shape: title, Summary, one section per question, "What
   I could not verify". Version 1, fingerprint pinned like the other built-ins.
2. **The plan card comes before any search.** A workflow can now `confirm`: `run_workflow` then prepares the call
   (inputs tidied and pinned, so the yes covers exactly these questions) and asks, every time (`always_asks`), with
   one line: topic, number of questions, "about N web pages" (a target the brief sets, not a hard cap: see Not done), "a few minutes", and that the cost shows in `/usage`.
   A no starts nothing. No dollar estimate: each step is routed on its own and Enzo cannot stand behind a number;
   the helper token cap (`ENZO_HELPER_TOKENS`) bounds each step.
3. **Citations are checked in code, not by a model** (`enzo.workflows.research`). After the writer, a finisher reads
   the `read_page` calls in the steps' own ledgers (the address asked for and the one it landed on). Every link or bare
   address in the report that is not one of those pages is taken out: a citation goes whole, a link inside a sentence
   keeps its words. Each is listed under "What I could not verify" (its name as code, which never links). A page seen
   only as a search snippet is no source. **What the apps open is what was checked:** matching links by text alone
   kept missing forms the renderer reads differently (a reference definition formed once a link is taken out, a
   title on the next line, `https&#58;//` in plain text, which remark-gfm reads before it looks for addresses). So a
   kept link is written out again in one plain form (`[words](address)`, `<address>`), and the text between kept
   links is made unable to form one: a `]` before `(` or `:` and a `<` before a scheme get a backslash, entity- and
   escape-spelled addresses are read first, and the check repeats until no address is left (taking one out can join
   its neighbours into another). Checked against the web app's own renderer (react-markdown + remark-gfm) on 80,000
   generated reports: no web link to a page not read. Mail links (`<mailto:…>`) are not sources and are left alone.
   Code (inline spans and blocks) keeps its characters exactly (no escapes, spacing kept), but its addresses are
   still checked: taking a link out can shift where a code block starts, and parsers disagree at the edges. The
   terminal app's table helper reads both forms written here (`<address>`, `[words](<address with \&>)`).
   Addresses compare without fragment and case of scheme and host, but a trailing slash counts (`/offers` and
   `/offers/` may be two pages); a bare address keeps balanced parentheses (`…/Example_(film)`, as remark-gfm reads
   it); a page read also counts in the form the page tool cited it to the step (parentheses `%`-encoded).
   Code then adds "Sources": the pages the report cites, in order. **Numbers too:** each number in a line that cites
   pages (a price, a size, a percentage; `1,899` equals `1899`) must be on one of the pages that line cites, as the
   step read it (the text in the ledger), counting a link's own words and not a list's own number. One that is not
   is listed as "“…”: N is not on the page it cites" (any address in the quoted words taken out); the
   sentence stays, flagged, since a page Enzo read only in part may still say it.
4. **Where it goes.** The checked report is saved as `Documents/Research/<title>.md` (`(2)` and so on if taken,
   including paths of hidden Library entries) and kept in the Library as delivered. The chat gets the title, the
   summary, what could not be verified, the sources and the file's path (the whole report would flood the chat).
   A partial report has no summary, so the chat shows it whole: its finished notes are the point.
   Word or PDF on request goes through the documents tools as for any Markdown.
5. **Ending early still gives what was found.** `Workflows.finishers` (by workflow name) also run when a run is
   stopped or fails: the notes of the questions that finished, checked the same way, as a report titled
   "(partial)", with the questions not researched listed. It is made after the run closes (a run is finished once)
   and kept with `WorkflowStore.set_result`; the apps already show a result under any run's line, and the chat's
   brain gets it with the reason it ended. If the finisher itself fails on a finished run, the run fails with "its
   result could not be checked and saved": an unchecked report is never shown as a checked one.
6. **`/research …`** is a built-in playbook (`research.md`), so it works in both apps through ADR 0060; the brain can
   also start the workflow from plain words. Built-in playbooks are now sorted by name everywhere (`research`
   before `research-a-topic`).
7. **One line of questions.** A list input can hold phrases (`Input.phrases`): typed on one line they are told apart
   by `|` or new lines, not spaces (`How far? | How heavy?`). New definition fields are
   left out of a definition's spec at their default, so the other built-ins keep their fingerprints.
8. **Its only start is the card.** `POST /workflows/{name}/runs` (the terminal's `/run`) refuses a `confirm` workflow, and
   the workflow list tells the user to ask in the chat instead of offering `/run`.

## Two sites for a main fact (2026-12-24, version 2)

Part of Enzo's own web agent (ADR 0128). A step now follows a page to the source it names, and looks for each fact the
answer rests on at a second site that does not just repeat the first; it reads up to 6 pages (was 4), and the card
says so. Code then checks it, as it checks links: a bullet of the Summary whose links all belong to one site
(`news.bbc.co.uk` and `bbc.co.uk` are one) is named under "What I could not verify" as "Found on one site only". It
stays in the report: a maker's own page can be the best source there is, but the reader should know it stands alone.
Two sites that copied the same press release still count as two; only the brief guards against that.

## Not done (yet)

- **Page-by-page progress** ("Reading 6 of 14 pages"): the chat shows the run's start, waits and end; `/runs` shows
  its steps.
- **A cost estimate in dollars** (decision 2).
- **A hard cap on pages per question.** The brief asks for at most 4 and the card says "about"; `max_steps` bounds
  model replies, not tool calls. A real cap needs a per-tool limit stored with each step's helper (a migration) and
  counted at dispatch across resumes.

## Eval task (2026-12-17)

The suite has a `research.cited` task (`enzo-core` v7, 21 tasks). A task marked `background` gets helpers and the
deep-research workflow in the eval harness, and the harness waits for every workflow run to end after each message
(inside the task's own timeout). The "user" says yes on the plan card; the second message asks where the report is.
It checks that: a report was saved under `Documents/Research/`; every link in it is a page a `read_page` call
fetched (the run's tool ledger, helpers' chats included); at least 2 different pages are cited; and the chat names
the report. It needs the internet (a live run). Offline, the scripted agent and fake web pass it, and a flawed agent
that never starts the workflow fails it. A link the writer invents is taken out by the finisher before the report is
saved, so the offline test asserts that it never reaches the saved report; the citation check itself is tested on
hand-made records.

## Consequences

- A made-up source cannot reach the user as a source, whatever the model writes.
- The report can still state something a page did not say in words (no number in it): the link check proves the
  page was read, the number check that its figures are there, not that it says the sentence. The writer is told to
  use only the notes, and each note carries its page.
- Restarts behave as for every workflow: a run picks up from its last finished step (ADR 0032).
