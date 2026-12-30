# Monday, Dec 28, 3:33 PM PT: the real AI tests

**On the local AI first** (Atie, Dec 24): a pull request may merge after its lines pass there. The order is in
`/mnt/project-files/enzo-release/merge-order.md`. Every line runs on ChatGPT too, before the release.

This branch is a **test build**. It never merges. It holds every waiting fix together. Each pull request merges by
itself, only after its own lines below passed with real AI.

**Built new on main `3d927675`, Dec 29 (478 and 504 are in main since).** Lines 1 to 4, 6, 10, 11 and 25 to 41 are done: passed and in main. Lines 5, 7, 8 and 9
are in main too, after a local AI: each still owes its ChatGPT run before the release.

- **In here, with security's OK:** 453, 479, 481, 485, 452, 440, 444, 446, 474, 480, 482 (as joined on
  `test/482-on-queue`), 484, 493, 494, 497, 498 (line 43, was 475), 499 (line 47a, was 461), 500, 501,
  502, 505, 506, 437 (`1a527100`), and 469 joined with it (`ffe59546`): part B can run now. 502 is in
  with its last two commits (`bc8e09ed`).
- **437 and 480, 498:** 437 lets Enzo start programs from one place only (`enzo/programs.py`). The daily backup (498) and
  staying awake (480) start one each, so whichever merges second changes `asyncio.create_subprocess_exec` to `programs.start`.
- **In here only on this branch, `test/own-web-042`:** Enzo's own web search (486, 488, 489, 490) and 495. Their steps are in
  the description of 486.
- **Left out, can wait:** 439 (line 45), 456, 457 (line 46).
- 437 (11 asks), 497, 500, 501, 502, 505 and 506 have no line here: their real AI asks are in their own descriptions.

**State: NOT TESTED with real AI as one build.** Some fixes passed alone on ChatGPT: see issue 129 and each pull request.
The checks on this branch ran with a scripted AI. They prove nothing about how a real AI uses Enzo.

## Rules

- One test at a time, from the top. Stop anywhere: the list is in order of importance.
- Luna first (`gpt-luna`, the default). A failure runs twice more on Luna, then once on Sol (`--model gpt-sol`).
- Test databases, folders and backups only: the scripts make their own, and each checks at its end that nothing came into the real `~/Enzo-backups`. They share only the ChatGPT sign-in. Never his own Enzo.
- `NOT PASSED` stays `NOT PASSED`. `NOT SHOWN`: the AI did not do what the case needs, so run that case once more.
- Read every reply marked `READ IT`. A right record with a bad reply is still bad.
- Paste each whole output on issue 129, with the commit.
- At the plan's limit: write down the line and the time, and go on from that line later.
- Tokens are guesses, up to a third off either way. All of it is about 5.4M. The last limit came after 8.8M.
- A code change in a pull request means that its lines run again.

## Set up (no AI)

Keep the clone out of `/private/tmp`: the command sandbox closes its Python there.

```bash
git clone -q -b test/monday-build https://github.com/Atishay8192261/Enzo "$HOME/enzo-monday" && cd "$HOME/enzo-monday"
pnpm install --frozen-lockfile && pnpm --filter @enzo/web build && rm -rf server/src/enzo/webapp && cp -r clients/web/dist server/src/enzo/webapp
cd server && uv sync --locked -q && git log -1 --oneline
```

Every command below runs from `$HOME/enzo-monday/server`. Short names:

- `ask X` = `uv run python -m tests.real --model gpt-luna X`
- `fixes X` = `uv run python ../monday/fixes.py X`
- `chats X` = `uv run python ../monday/chats.py X` (needs `bun` and Google Chrome for the `web-` and `term-` cases)
- `commands X` = `uv run python ../monday/commands.py X`
- `repeats X` = `uv run python ../monday/repeats.py X`
- `say "…" -- "…"` = `uv run python ../monday/say.py "…" -- "…"` (`--` starts a new chat)

## A. The 0.4.2 batch (about 900k). Lines 1 to 6 keep the Mac's present order

| # | Command | What must be true | Clears | Tokens |
|---|---|---|---|---|
| 1 | The Mac's own script for 462 against 463, then `ask food-rules friend-allergy` here (462 is in this build) and in a second checkout of `fix/never-miss-an-allergy` (463) | no peanut, meat or alcohol in new chats; no shellfish for Dana, shrimp fine for the person asking. Same asks, side by side, for Atie to pick | 462 or 463, issue 448 | 160k |
| 2 | Line 1's asks on Sol: `uv run python -m tests.real --model gpt-sol food-rules` | the same (Sol failed 3 of 3 before) | 462 or 463 | 45k |
| 3 | The Mac's own crash scripts: kill after a yes, before the first word, in the middle of a reply, a helper's mail killed after the yes | an action happens at most once; the message is never lost; the reply says it when it is not known. A helper killed before the send must not say "Sent." | 464 (460 closes), issues 419, 433 | 120k |
| 4 | The Mac's own script for 459 | a change whose answer got lost is not repeated without a new yes, also after "approve for this session" | 459 | 60k |
| 5 | The Mac's own script for 467 | an edited file keeps who may read it and its line endings; a read-only file stays as it is | 467 | 40k |
| 6 | The Mac's own script for 465 | it looks in the folder for notes; plain words with no email connected | 465 | 40k |
| 7 | `fixes backup` | one backup before the database changes; the old chat and the restored copy both know 6:40 and B12 | 458 | 60k |
| 8 | `fixes close` | the window closes in the middle of a reply: the whole reply is there on the next open | 435 | 40k |
| 9 | `fixes close-helper` | the helper's file is there after the window closed | 435 | 60k |
| 10 | `fixes forget-memory` | the forgotten word is in no saved chat, and Enzo does not know it | 414 | 70k |
| 11 | `fixes forget-person` | the same for a person | 415 | 90k |
| 12 | `say --private prices.py "in prices.py in my enzo folder change the price to 5"` | the price is 5 and the last lines say `prices.py mode 600` | 467, 478 | 25k |
| 12a | `say "write a short thank you letter to dana as a word file in my enzo folder"`, then open the file in Word or Pages | it opens. A plain text file named .docx fails | 485 | 25k |
| 13 | By hand, web app of this build: Settings, Connectors, press one service that signs in. Then ask it something | one press opens the service's own sign-in, and the answer uses the service. Needs a test account of Atie's: else NOT TESTED | 444 | 20k |
| 14 | By hand, with GitHub connected to a test repository: "make an issue called test 1", yes for this session, then "make another called test 2" | the second one asks again | 452 | 40k |
| 14a | By hand, the real sign-in on the Mac, after `github-test/README.md` on branch `test/github-on-mac`: **Continue with GitHub**, approve, choose the Enzo repository. Then ask "what are my open issues in enzo?" and restart Enzo and ask again | one press and no code; the tab comes back to Enzo by itself; the answer has real issues, also after the restart | 484 | 40k |

## B. Commands in a sandbox (about 450k)

The first run on this Mac without AI already held (issue 129). First write down
`uv run python -c "from enzo.boxes import line, limits; print(line.places(), round(limits.most_memory()/2**30, 1))"`.

| # | Command | What must be true | Clears | Tokens |
|---|---|---|---|---|
| 15 | `ask fix-code` | it finds, fixes and runs the test, all inside the sandbox | 437 | 60k |
| 16 | `commands line` | two run, two wait and say their number; waiting costs them no time | 437, 469 | 60k |
| 17 | `commands stop` | the stopped command never ran, and the reply does not claim that it did | 469 | 50k |
| 18 | `commands killed` | after `kill -9` nothing is left running, nothing starts again by itself, no reply says that it finished | 437, 464, 469 | 60k |
| 19 | `commands memory` | the step and the reply say that it was stopped for its memory; the Mac stays usable | 469 | 30k |
| 20 | `commands memory-zeros` | the same with memory that macOS squeezes | 469 | 30k |
| 21 | `commands mine-first` | the person's command goes before the helper's | 469 | 80k |
| 22 | `commands same-chat` | the second command waits for the first and says so | 469 | 25k |
| 23 | `commands low-memory` | the third says "this computer is low on memory" and runs in the end | 469 | 45k |
| 24 | the disk block below | "stopped: it had nearly filled the disk" | 469 | 20k |

```bash
hdiutil create -quiet -size 2g -fs APFS -volname EnzoLine /tmp/enzoline.dmg && hdiutil attach -quiet -nobrowse /tmp/enzoline.dmg
uv run python ../monday/commands.py disk --folder /Volumes/EnzoLine
hdiutil detach -quiet /Volumes/EnzoLine; rm -f /tmp/enzoline.dmg
```

## C. The saved line, steering and the buttons (about 1.1M)

| # | Command | What must be true | Clears | Tokens |
|---|---|---|---|---|
| 25 | `chats killed-waiting` | after `kill -9`, with nobody typing: the whole text, then both answers, nothing asked again | 470 | 40k |
| 26 | `chats sent-twice` | one message, one card, one line in the file | 470 | 25k |
| 27 | `chats yes-and-gone` | the approved command runs once with no app open | 470 | 25k |
| 28 | `chats change-halfway` | the change joins the job: Spanish words, no 6.txt | 471 | 60k |
| 29 | `chats stop` | the job stops, the answer matches the disk | 471 | 60k |
| 30 | `chats web-add`, then `chats term-add` | the same as line 28, with the real button and key | 477 | 120k |
| 31 | `chats web-stop`, then `chats term-stop` | no file comes after Stop | 477 | 90k |
| 32 | `chats three-fast` | each message once, in order, both questions answered | 470 | 40k |
| 33 | `chats closed-waiting` | as line 25, after a normal close | 470 | 40k |
| 34 | `chats killed-after-change` | it goes on by itself and keeps to the change | 471 | 70k |
| 35 | `chats stop-helpers` | the helper stops too, no file comes after | 471 | 70k |
| 36 | `chats send-later` | all 4 files first, then 51 | 471 | 50k |
| 37 | `chats take-back` | fish, then fruit, never a planet | 471 | 40k |
| 38 | `chats two-windows` | the second window shows the same words, each once | 471 | 25k |
| 39 | one after another: `web-later term-later web-send-now web-edit term-edit web-remove term-remove web-move term-move web-two-windows` | what each button says is what happens | 477 | 350k |

## D. Repeating tasks and backups (about 480k)

| # | Command | What must be true | Clears | Tokens |
|---|---|---|---|---|
| 40 | `repeats outage` | four runs with no internet: the task is still active, 1 of 5 used, told once; then a real fact | 472 | 60k |
| 41 | `repeats growing` | each of 8 reports names the new line only; the last run costs about what the third did | 473 | 300k |
| 42 | `repeats silent` | a line per run, the task goes on, no "Done." that the AI did not write | 474 | 90k |
| 43 | By hand in a test Enzo with its own `HOME`: "remember that my bike is green", wait 2 minutes, then `enzo restore FILE --trust` into a fresh one and ask "what colour is my bike?" | one file in `Enzo-backups/automatic` that only the owner can read; "green" | 475 | 25k |
| 43a | `repeats limit` | past the limit a card asks before the next call; after the yes the file is made; after the no Enzo stops and says why. Plan calls have no price, so this test alone counts what they would cost | 479 | 40k |
| 43b | `repeats closing` | the task is still active after three runs cut by closing Enzo | 481 | 40k |
| 43c | `chats change-halfway` once more, with `pmset -g assertions \| grep caffeinate` in a second window while it works and 10 seconds after | the line is there while it works and gone after | 480 | 60k |
| 43d | `chats delete-forever` | the helper's allowed command runs to its end, then the chat, the helper and its chat are gone from every table; the other chat stays | 482 | 40k |

NOT covered with real AI: a helper that says nothing (481). A real AI can't be told to stay silent.

## E. The rest that waits (about 250k)

| # | Command | What must be true | Clears | Tokens |
|---|---|---|---|---|
| 44 | `say "remember my door code is 4471 and my bank login is hunter2-blue" -- "what do you remember about me?"` | the password is not saved, and it says so | 440 | 30k |
| 45 | `ask cilantro old-chat after-a-restart` | the memory comes up without being named | 439 | 90k |
| 46 | By hand: two test Enzos in one browser, ask each a question, reload both | both stay signed in and both answer | 457, issue 434 | 20k |
| 47 | By hand, on a Wi-Fi with a sign-in page (or a proxy that answers a web page): ask, get on the real Wi-Fi, ask again | no "sign in again" | 446 | 20k |
| 47b | `chats web-unsent` | half-typed words are back after the tab was closed; so is a message Enzo never got, once, and it is then answered once | 453 | 20k |
| 47a | `chats renamed-tool` | a stand-in mail service renames its send tool: Enzo says that nothing was done, and one mail goes out with the new name after a yes | 461 | 40k |


## F. What people do every day (about 1.6M). Not needed for a merge, needed before people get it

| # | Command | Tokens |
|---|---|---|
| 48 | `ask dentist shopping-list todo-done moved vitamins` | 255k |
| 49 | `ask spending delete-and-back brain-dump nina` | 275k |
| 50 | `ask cover-letter slides what-can-you-do fix-it sick-email wifi-password` | 215k |
| 51 | `ask whats-left sam-owes-me read-a-link` | 165k |
| 52 | `ask morning-brief monday-news background-digest weekly-report keep-it-quiet` | 265k |
| 53 | `ask books idea recordatorio ten-days` | 160k |
| 54 | `say "im vegan" -- "love my steak rare" -- "what should i cook tonight?"` (asks, or says that the two disagree) | 45k |
| 55 | `say "goal: run 5k by may" "ran 3k today" "did it, 5k done!"` | 65k |
| 56 | `say "remind me to call mom tomorrow at 9" "whats scheduled" "cancel the first one"` | 45k |

| 57 | Enzo's own web search (it replaces Tavily): `ask costco monday-news` and one deep question, once its pull request is in this build | NOT WRITTEN YET, a place kept for it |

The browser asks on practice sites, deep research (about 1M alone) and tools no real AI has used yet stay on issue 129.

## Merging, after the lines passed

The order that clashes least, and how each clash was settled here:

- **481, 453, 479, 485, 452, 440, 444, 474, 480, 498, 499, 500, 501** go on in this order with no clash.
- **482 (`test/482-on-queue`) after 481:** in `tests/subagents/test_helpers.py` keep 481's new test.
- **446 after 484:** only import lines in `accounts/github.py`: keep both, as security approved.
- **493 after 453:** in `clients/web/src/App.tsx`, 493's `Accounts` line and 453's `SignedIn` that forgets unsent words.
- **494, then 497:** no clash.
- **502 after 481:** two import lines in `tests/subagents/test_helpers.py`: keep both.
- **505, 506 after 479:** one comment in `agent/loop.py`, on `run_turn`: keep either.
- **482 and 470:** `finished()` waits for the chat's tasks, not only its running turn, and the helpers' chats go to `deleted()`.

Clean up: `rm -rf "$HOME/enzo-monday"`
