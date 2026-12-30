# ADR 0118 — Every command and browser job runs in a box Enzo manages

- **Status:** Accepted (2026-12-23); built so far: the command box (2, 6), how many commands and how much one may use (4). Next: browsers (3, 5), what the user sees (7). Asked for by Atishay, 2026-12-22: "how many sandboxes are spun, when they are killed,
  replaced, respawned, and how many are for one job".
- **Spec:** §7.2.2 (shell), §7.2.4 (browser), §9.5 (helpers), §12.2–12.4 (authority, gating, outside content), §14 (honest limits)
- **Changes:** ADR 0027 #12 (one browser task at a time), ADR 0039 #3 and #5 (a command reaches everything the user can; clean-up).
- **Works with:** the queue (ADR 0117) and "never twice after a crash" (ADR 0116).

People read "sandbox"; the code and this note say "box", because `sandbox` already names Chrome's own and the demo's.

## Context: what happens today (measured on main 45e1a04, 2026-12-23)

| Case | Today |
| --- | --- |
| Command reads `~/.ssh`, writes outside the Enzo folder, reaches this computer's own services | all three work |
| Commands at once, memory per command | no limit (40 ran together; one took 3 GB) |
| Enzo is killed while a command runs | the command keeps running; nothing stops it at the next start |
| Two chats want the browser | the second is refused: "the browser is busy" |
| Enzo is killed while a browser works | the page and the place in the job are lost |

The approval card is the only guard: a yes to `python tool.py` is a yes to whatever `tool.py` does.

## How others do it (read 2026-12-22 and 23)

| Product | Isolation | Lifecycle |
| --- | --- | --- |
| Claude Code | macOS Seatbelt; Linux bubblewrap + socat (installed by the user). Off until turned on, and by default runs without it when it cannot start | idle sessions stopped after 1 h, resumed from disk; a shell command is never restarted by itself; under memory pressure only idle work is stopped |
| Codex | Seatbelt; Linux bubblewrap + seccomp with its own copy as a backup; no network by default; proxy for allowed hosts | per command; children inherit the box |
| Muse (Meta) | one cloud computer per person; the agent in a systemd-nspawn cell; approvals, keys and the database outside it | not described: sleep, limits, queues |
| OpenHands | one container per chat by default | paused when idle, resumed on opening, 12 h at most, later deleted |
| E2B | a small virtual machine | 5 min by default, 1 h or 24 h at most; pause keeps files and memory, or files only |
| Modal | a container | 5 min by default, 24 h at most, idle limit, a named reason for every ending |

Taken from them: the box is separate from the yes; secrets and approvals live outside it; idle work is paused to disk, not
kept in memory; active work is never reaped; every ending has a name; a command is never re-run by itself.

## Decision

### 1. A box, and one idea of a job
- A **job** is one turn of work in one chat (a message, a helper's brief, a workflow step, a scheduled run). The queue owns
  jobs: order, saving, resuming. A **box** is where a job's command or browser runs. Boxes never start, retry or resume work.
- One job has at most **one command box and one browser box**. Two commands of one job run one after the other.

### 2. The command box (nothing to install)
- **Keeper:** each command runs under a tiny process of its own (`enzo/boxes/keeper.py`, standard library only). It holds a pipe
  from Enzo. When the pipe closes (done, stopped, out of time, or Enzo itself died) it stops everything the command started.
- **macOS:** Seatbelt through `/usr/bin/sandbox-exec`, everything refused unless allowed. **Linux:** Landlock (files,
  signals) and seccomp (sockets), called directly. Both work without root and without a package.
- **Reads:** the system, the Enzo folder (or the project), installed tools (known tool folders, exactly the folders on `PATH`; `.`, empty
  entries and the home folder are skipped), and paths the approved command names.
- **Changes:** the Enzo folder (or the project), a temporary folder of its own (caches too) deleted with it, and paths the
  command names.
- **The card says in one line** what is opened beyond the folder ("opening ~/Documents/a.pdf", "with internet (it could send files out)"),
  before the command, so nothing in the command's text can pass for Enzo's words. What a command plainly needs (a download, a local server)
  is on its first card (`enzo.boxes.needs`), so one job costs one yes.
  The yes covers where those paths lead now: a link changed before the run stops it.
- **Hidden files are closed, also when named** (a name that starts with a dot, and `~/Library` on a Mac), at any depth of a folder that
  the command names: programs keep keys there, and what runs later by itself (shell start files, git hooks, LaunchAgents). No list of
  known keys is ever complete (security review), so it is the other way round: a short list of tool folders is open for reading,
  and any other hidden file only on **a card of its own** that says what hidden means. It asks every time, and opens for reading only.
- **Never opened at all:** Enzo's own folders, and the best known places for keys (`~/.ssh`, cloud sign-ins, keychains, browser
  profiles, mail). **Never changed:** the system, installed tools, folders on `PATH`.
- **The home folder itself is never opened**, named or not, only its list of names. The same for every folder above it, and for `/tmp` and
  other drives as a whole.
- **git gets a cleaned copy of the user's settings** (name, email, how it merges): no helpers, aliases, rewritten addresses, hooks or
  included files. pip and npm are told not to look for theirs.
- **Undone when the command ends** (Linux cannot close one file inside an open folder, so both systems do it this way): changes to
  Memory.md, People.md and Goals.md, which Enzo reads back as the user's own words (nothing reads them while a command runs, and the changed copy is kept
  beside them); git hooks, and git settings that make git run something, in every folder that git could take for a repository, at any depth, also in
  one the command made. Names, remotes and branches stay, and so do hooks that a moved repository already had.
- **Network:** off, unless the command asks and the card says so. Two different yeses: `internet`, and `this_computer` for programs on this
  computer (a local database, a server it starts). macOS tells them apart by address. Linux can only by port, from 6.7: with
  `internet` a command connects to web, name and git ports only, and `this_computer` gives both. Before 6.7 `internet` gives both. The card says
  what is really open, and that a command with the internet could send out files from the folder.
- **GitHub, signed in (2026-12-30):** eight commands run in a box with the sign-in of the user's own `gh` (ADR 0132): list, view, create and
  comment, for issues and pull requests, each in one exact form (`enzo.boxes.github`). The card says "signed in to GitHub as you", and Enzo
  adds the repository to the command (`-R owner/name`), so the card says where it goes.
  - **Safe by how it is built, not by a list of what is bad** (that was tried first, and did not hold): Enzo reads the values, each of a known
    kind, and writes the command line itself, every value in one word with its flag. The box holds nothing of the user's: not the Enzo
    folder, no repository, no file. So no setting, hook, link or pattern there can make it run or send anything.
  - **How it gets in:** after the yes, Enzo asks `gh` for its sign-in and writes it to a file in the command's own folder, which is
    closed to every other command and deleted with the box, also when Enzo is killed. "[hidden]" stands for it in what a command prints.
    Killed together with its keeper, Enzo deletes it at its next start. `gh` is told a proxy that is not there for every address but GitHub's.
  - **Everything else that needs the sign-in** (a push, a pull from GitHub, any other `gh`) runs outside the box, on the card that says so, as in
    0.4.1. Only the command decides that: the words of a message, a note or a comment in it are left out (`enzo.boxes.needs`).
- **What Enzo starts by itself (2026-12-30)** runs outside every box, with no card: `git` for a project's state, `gh`, `rg`, `uv`, `ssh`. A command
  could leave a program with such a name in its own folder, and that folder is on Enzo's `PATH` when Enzo was started where a project is
  active. So Enzo takes programs only from folders no box may ever change (the system's, and the tool folders of the home folder), never
  from the Enzo folder or a project, follows links on the way, and gives what it starts that same short `PATH` (`enzo.programs`). A test
  fails on a start that goes round it. A program that is only in `~/bin` or `~/miniconda3` is not used by Enzo itself; the user's own
  commands still find it, with their whole `PATH`.
- **A character that shows nothing**, or turns the others around, stands on the card as its number (`⟨U+202E⟩`).
- **Shared memory:** Linux programs share memory in `/dev/shm`, which opens whole or not at all. It opens only while no other program of
  this user has something there; Python's `multiprocessing` needs it. Enzo's own database keeps its shared memory in its own folder.
- **Something was refused:** the result says what ("The sandbox kept the command from ~/Music/a.mp3") and the way on. Wider
  access is a new card that names it. When neither a path nor the internet helps (Docker, Homebrew, opening an app, a key), the
  command can ask to run **outside the sandbox**, on a card that says it can reach the whole computer, and why. That is the last
  way out, in code: it is refused until the same command failed inside for a reason a narrower ask cannot fix, or names a program no box can run. It asks every time;
  "for this session" is not offered. Enzo never does it by itself.
- **No box, no command:** if the box cannot be made, or its folder cannot be written, nothing runs. Where a computer cannot
  box at all, the card says so before the yes.

### 3. The browser box
- Chrome keeps its own sandbox. It is **not** put inside ours: on macOS a boxed Chrome cannot start its own sandbox and would
  need `--no-sandbox`, which is weaker. The guard on sites (ADR 0027 #10) stays.
- Each box is its own Chrome process and its own profile folder, so one crash ends one job. Sign-ins of the approved sites are
  copied in at the start and back to Enzo's profile at the end; the box sees no other site's sign-in. Only the approved
  sites go back, per cookie and per site storage, the newest winning. A site that signs in through Google needs Google's
  own sign-in, and the card says that this opens the whole Google account.
- **Two jobs on the same site:** the second waits for the first, so a site that renews its sign-in on each use never sees two.
- **Copies on disk** are private to the user, deleted with the box, and first of all at every start and when a chat is deleted. A
  job that crashed before copying back loses only a sign-in made in it.
- Chrome is driven through a pipe, never a debugging port, and Playwright's helper process ends with the last browser
  (it stays at about 99 MB today, measured on a Mac).
- The **saved place** (task, approved sites, last address, when) is written after every step. After a crash the job that owned
  it goes on from there with a fresh page. What was typed into a form is never saved, and the brain is told so.

### 4. How many
- **Browsers:** one for every 4 GB of memory, from 1 to 4 (8 GB: 2, 16 GB: 4). Measured on Linux with Chrome 159, blank page: about 160 MB of its own for
  the first and 60 to 110 MB for each more; real pages need far more, so the limit is set by memory, not by that number.
- **Commands:** as many as the computer has processors, from 2 to 8.
- **Memory:** a command box may use a quarter of the computer's memory (at least 1 GB). Past it the box is stopped, and the
  answer says why. Neither Seatbelt nor Landlock does this: Enzo adds up the box's processes every second, on both systems (memory that they share counts once; on macOS it is what Activity Monitor shows, compressed memory too). On Linux a full memory takes the command first, never Enzo or its database.
- **Disk:** a command that took more than 200 MB and left less than 1 GB free is stopped, before Enzo's database has no room.
- **Computer nearly full:** with less than 1.5 GB free, no second browser starts and no more than two commands run; the
  rest wait, and look again every second. Work already running is never stopped to make room.
- **In line:** when all are busy the job waits, first come first served, the user's own chats before background work. The
  step's own line says "waits for a free place: number 2 in line". Waiting does not use up the step's time, and Stop leaves the
  line. The line is in memory only: after a restart the queue (ADR 0117) decides what goes on.

### 5. The life of a box

| State | Means | Ends by |
| --- | --- | --- |
| waiting | in line | a slot, Stop |
| running | a step is using it | the step |
| idle | between two steps of its job | the next step, or the job's end |
| kept | the job waits for the person's yes, or for them to type a secret | their answer; after 10 min, or sooner when another job waits for a browser, it is put away. Never while they have control or type |
| put away | nothing runs; the saved place stays on disk 7 days | the job going on: it opens again |
| ended | with a reason: done, stopped by you, out of time, too much memory, browser crashed, Enzo restarted, put away too long | |

- A crashed browser is replaced **once** per job from its saved place; a second crash ends the step with the reason.
- A command cut off is **never** run again by itself (ADR 0116). What it had printed is kept and shown.
- At start, before any job goes on: everything a dead Enzo left (processes, temporary folders) is cleaned up.

### 6. "Stop everything of this turn, and tell me it is really gone"
`boxes.stop_turn(turn_id) -> Gone(sure, left)`, for the queue: before a cut turn goes on, when a stuck one is cut, when a chat
is deleted. It works after a crash too, because every box has a small folder on disk (turn, kind, its mark, its temporary
files), written **before** the first process starts. The keeper holds a lock on it and deletes the folder itself only once
nothing is left. So: no folder means gone; a locked one means its keeper is still stopping it (wait); an unlocked one means
the keeper itself was killed, and Enzo looks for what is left by the box's mark.

| | Sure it is gone? |
| --- | --- |
| Commands, and children that left the group | yes, on both |
| The keeper was killed too, macOS | yes: each box allows one service name nobody has, and Enzo asks the system which processes may use it. A box cannot be left or replaced |
| The keeper was killed too, Linux | found by a mark in the environment; a program that cleared it can be missed, so the answer is "not sure", once. From Linux 6.12 a boxed command cannot kill its keeper |
| The computer restarted since | yes |
| Browser | yes: every Chrome process names its profile folder |
| Desktop apps | clicks and typing happen inside Enzo and stop with it; an app Enzo opened stays open |

Waiting for a keeper has a limit (7 s), then Enzo stops what it can find. "Not sure" never blocks a chat: the queue asks the
person once ("a program it started may still run: go on?") and goes on with their yes.

### 7. What the user sees
- The step's own words say it: "Waiting for a free browser", "Stopped: it used more than 4 GB".
- "Running now" lists boxes with their job and a Stop. `enzo doctor` says how commands are boxed here and how many may run.
- Cards stay as they are, with one more line when a command can use the internet. A box never replaces a yes.

## What is weaker where (honest)

- **Names can be seen:** on Linux the names of files in closed folders can be listed, not what is in them.
- **A new file outside the folder:** Linux can only open the folder it goes in, so `> ~/Desktop/a.csv` opens the Desktop, and
  the card says so. macOS opens just that file. Directly in the home folder Linux refuses.
- **Linux before 6.12:** a command can signal the user's other programs, Enzo included.
- **Local servers:** with `this_computer` a command reaches every local port, not only its own. Enzo's own need a token or a password.
- **Linux with `internet`:** a program on this computer that listens on a web port (80, 443) can be reached, and other ports of
  other computers cannot (a remote database): that needs `this_computer`.
- **A named folder with hidden files in it (Linux):** what is beside them opens one by one, so no new file can be made there.
- **A company's own package index** set in pip's, npm's or cargo's settings is not used: that needs outside the sandbox.
- **Files that run later in an editor** (`.vscode`, `.envrc`, a `Makefile`) inside a project can still be changed.
- **GitHub's sign-in:** that it goes nowhere else rests on `gh` keeping to its proxy, not on the system.
- **A private repository cloned by `git clone https://…`** fails in the box first, so it costs two yeses; `gh repo clone` costs one.
- **No virtual machine:** a hole in the system's kernel is a hole in the box.
- **`sandbox-exec`** is marked deprecated by Apple; Codex and Claude Code rely on it too.

## A command that worked in 0.4.1 and now asks for more

| Command | Now |
| --- | --- |
| `pip install`, `npm install`, `git fetch`, `curl` | asks with the internet; caches go to its own temporary folder |
| `gh issue` and `gh pr`: list, view, create, comment | in a box of their own, signed in as the user's `gh` |
| Other `gh`, `git push`, `git pull` from GitHub | outside its box, every time |
| git over SSH, `aws` | their keys are closed: outside its box, every time |
| Docker, Homebrew, `open`, `osascript`, `sudo` | outside its box |
| A script that reads `~/Documents` without naming it | refused, with the path; asked again with the path in the command |
| `pytest` with a local database or server | asks with access to programs on this computer |
| A file in `/tmp` | refused: `$TMPDIR`, or the folder it runs in |
| Reads `~/.zshrc`, or `.env` in another project | asks on its own card for a hidden file |

## Rejected

- **Docker or a virtual machine:** strongest, but not on a plain laptop, and hundreds of MB. **bubblewrap:** not on a plain Ubuntu
  server, and Ubuntu 24.04 blocks it without an admin's change; Landlock needs neither. **A cloud sandbox:** the user's
  files would leave their machine, and it costs money (local-first, 2026-11-18).
- **One Chrome with several contexts:** saves about 300 MB of shared memory at four (1.8 GB against 3.9 GB counted with
  shared pages), but one crash or one runaway page ends every job.
- **A pool of warm browsers:** Chrome starts in 0.2 s once it has run before (Linux, measured), and an idle one holds memory all day.
- **Freezing processes to pause (SIGSTOP):** keeps the memory, dies with a restart, and pages time out.
- **Letting a command outlive Enzo:** it would act with nobody able to see or stop it.
- **A list of allowed websites per command, through a proxy:** good, later; it needs a card that lists them.

## Order of work
1. Commands die with Enzo, and leftovers are cleaned at start (keeper, no box yet).
2. The box itself, on both systems, with break-out tests. 3. Limits and the line for commands.
4. Browser boxes: several at once, the line. 5. The saved place and the restart. 6. "Running now", `enzo doctor`, docs.

## Verified

- **Ways out that must fail, each with its test** (`tests/boxes/test_box.py`, `test_ways_out.py`: 31 of its 32 failed on the first version), on Linux and in CI on macOS: reading files and keys without naming them, by
  a glob, a link, a parent folder or a comment; Enzo's own folders; writing elsewhere; start files, LaunchAgents and `PATH`; a local port; a
  socket file; killing Enzo or the keeper; Enzo's settings through `/proc`; changing Memory.md; git hooks and settings; a link changed after the yes.
- **The line and the limits** (`tests/boxes/test_line.py`, real processes): order, the user first, one of a job at a time, Stop, low memory,
  too much memory, a nearly full disk.
- **Everyday work that must not break:** files, `mktemp`, Python with `multiprocessing`, git, a named file outside the folder, the internet.
- **Leftovers:** programs that left the group in three ways, one with a cleared environment; an endless fork loop; the keeper killed too.
- **Cost, Linux:** 42 ms to start and stop a boxed command, 58 ms with everything around it (83 ms with 20,000 files in the folder); 3 ms before. macOS 26 on an
  M5: `sandbox-exec` alone takes 60 ms, against 24 ms for a plain `sh`.
- **Not tested:** Linux before 6.12, Linux on ARM, and macOS before 26.
