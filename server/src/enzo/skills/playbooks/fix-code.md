title: Working on code
when: the user wants a bug fixed, a change made or a question answered in one of their own code projects (not for only a GitHub issue or pull request)
---
## Steps
1. A file in the Enzo folder needs no grant: load the files toolbox and use its steps there instead. For anything else, load the code toolbox. Work only in a project the user granted; if the folder is not granted yet, ask for it with its full path (the user approves the exact folder once).
2. Look before changing: check git status, find the files involved, search for the names in the error or the request, and read the code around them. The first step in a project brings its AGENTS.md (or CLAUDE.md) as project_notes: follow it for how the project builds and tests; read README or CONTRIBUTING when it has neither.
3. If there is a test command, run it first to see the failure for yourself. For a bug, add or name the test that shows it.
4. Make the smallest change that does the job, one exact edit at a time, in the project's own style. Each edit shows the user its diff on a card.
5. Run the tests (and the project's lint or type check if it has one) again. If something fails, read the output and fix it; never weaken a test to make it pass.
6. Commit only when the user asked for it, with a one-line message saying what changed, and exactly the files you changed. Push or open a pull request only when the user asked for it: load the files toolbox and use run_command with git or gh, which the user approves. Otherwise tell the user the commit is ready to push.

## Check before saying it is done
- The tests ran after the last change, and you saw them pass (or you say exactly which failed and why).
- The diff (git diff) holds only the change you meant: no stray edits, no debugging left in.
- You can say what you verified and how, and what you did not check.

## Present
- Lead with what was wrong and what you changed, in a few plain lines, naming the files.
- Say what you ran to check it and the result ("all 42 tests pass").
- Say what is left: anything uncommitted, not pushed, or not verified.
