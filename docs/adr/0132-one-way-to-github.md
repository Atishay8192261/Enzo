# ADR 0132 — One way to GitHub: the connected account, else the user's own `gh`

- **Status:** Proposed (2026-12-26). Atishay: keep the GitHub button, make the terminal way good enough to need no
  connector, and settle which one the AI uses when both exist. Needs a security review before it merges.
- **Spec:** §3 step 2, §8.2, §12.3–12.5. Builds on ADR 0012 (GitHub connector), 0039 (commands) and 0040 (toolboxes).

## Context

Many people have GitHub's `gh` command signed in already. Measured on 2026-12-26 with `gh` signed in and no account
connected (local gpt-oss-20b): 0 of 6 GitHub asks were answered and `gh` was never run. The brain was never told GitHub
could be reached or connected, so it searched the public web for a private repository and gave up. Had it used
`run_command`, every look would have needed its own card ("sends something").

## Decision

1. **Enzo's code picks the way; the brain sees one.**

   | GitHub account connected | `gh` installed | What the brain has |
   |---|---|---|
   | yes | yes or no | the "github" toolbox: the account's tools (ADR 0012) |
   | no | yes | `look_on_github`, which runs `gh`, offered from the start |
   | no | no | the same tool, which says GitHub is not connected |

   `look_on_github` is one small tool (about 290 tokens). Behind a toolbox, gpt-oss-20b missed it in 3 of 4 asks: it searched
   the web, or called it without loading it.

2. **The connected account wins.** The person chose it in Enzo and picked its repositories; `gh` reaches all of theirs. For
   the same reason an account that fails (offline, sign-in ended) is never swapped for `gh`: Enzo says what is wrong.
3. **`look_on_github` only looks, so it needs no card**, like the account's reads. A fixed list of reading commands, plus
   `gh api` for one address under `repos/` with only `--jq` and `--paginate`. No shell. Refused before `gh` starts: every
   change, `auth`, aliases, extensions, opening a browser, waiting, and any computer but github.com (a repository written
   `evil.com/a/b` would be asked there). Its words pass the private-details check as a search; its output is fenced.
   Commits come one line each, and any other long raw `gh api` answer is refused with how to ask for less: 30 commits are
   110,000 characters of JSON, and the model read five parts of it and then answered nothing.
4. **Every change is a `run_command`** with `gh` or `git`: a card with the exact text, every time (ADR 0049). A change asked
   of `look_on_github`, and a push asked of `run_in_project`, are refused with the exact calls that make them, written by
   Enzo's code. Measured on 2026-12-29 (ChatGPT, gpt-6-luna): told only "use run_command", or by the code playbook that
   "Enzo never pushes", it answered that Enzo can't open an issue or push. This ends "no push" in ADR 0041 #3: the push
   still isn't `run_in_project`'s, and always asks.
5. **No sign-in check beforehand.** `gh` says it is signed out when it is used (exit 4), also in the middle of a job, and
   Enzo answers "GitHub is not connected", which picks the request up after a sign-in (ADR 0088). No token is ever read.
6. **The tool is there without `gh` too.** Without it, the brain searched the web for a private repository and offered to
   take a token in the chat. `gh` installed while Enzo runs is found at the next look.
7. A demo Enzo (ADR 0103) never gets the tool.
8. **Git in a command signs in to github.com as `gh` does**, when `gh` is signed in (`enzo.tools.gh_git`). Measured the same
   day: `git clone git@github.com:…` failed, because a command gets no ssh key helper, and Enzo proposed `gh auth setup-git`,
   which changes the user's own git settings. Now the command's environment holds git settings for that one command: `gh` as
   the only password helper for `https://github.com`, and ssh addresses there read as https, but only when a quick
   `git ls-remote` shows that ssh doesn't work. Only a command that names `git` or `gh` and a step that reaches a server gets
   this. `gh auth setup-git` is refused, with why.
9. **When the AI takes a wrong turn, Enzo's answer names the right one.** Real runs (gpt-6-luna, 2026-12-29) looked for a
   GitHub repository among the folders on this computer, looked with no repository named, cloned by name alone, and drew a
   card with `show_card` and called it the approval card. Each of those answers now says what to do next.

## Consequences

- With only `gh`, Enzo can read **every** repository that sign-in reaches, without a card. Someone who wants Enzo to see
  only a few connects the account and picks them.
- With the account connected, a command the user approves can still use `gh`: the card shows it.
- Two GitHub accounts: `gh`'s active one is used. An always-on Enzo uses the `gh` of the machine it runs on.
- Watches on pull requests and the check-my-prs workflow still need the connected account.
- ADR 0118 (a sandbox per command) closes `gh`'s sign-in. This tool runs outside that box, which its fixed list allows. A
  command that is only `git` and `gh` gets the sign-in in its box; #8's settings are for one that runs outside.

- **What #8 opens:** nothing new. A command the user approved could already use that sign-in by calling `gh`. Enzo never
  sees the token (the check's output goes nowhere), it is in no setting, and git gives it to no other helper, so the Mac's
  Keychain gets no copy. The cost is up to a second per command, and one look at a public repository (`cli/cli`) over ssh.
- With `gh` signed in as one account and a saved https password for another, Enzo's commands use `gh`'s.
- A script that runs git inside, and a project's add-on servers, get none of this.

## Alternatives

- **Pass `SSH_AUTH_SOCK` on:** every approved command, and whatever it starts, could then sign in as the user to every
  server their keys open, not only GitHub. It also doesn't help when GitHub's own key isn't known on the computer.

- **Offer both and let the brain choose:** a small model picks badly, and a wrong pick widens what Enzo reads.
- **`gh` first when signed in:** a person who picked three repositories would have Enzo reading all of them.
- **Let `run_command` skip the card for `gh pr list`:** that needs a shell parser that is never wrong.
