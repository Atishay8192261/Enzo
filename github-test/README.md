# Mac run for PR 484: GitHub in one click

**State: NOT TESTED with the real GitHub or real AI.** The script ran on the cloud computer with stand-ins only, to see that it works.

Atie must be there for about the first half. The rest (the real AI asks) runs alone. `ATIE IS DONE HERE` says when.

## 1. Set up (the Mac session, nothing of Atie's)

```bash
D="$HOME/EnzoTests/github" && git clone -q -b test/github-on-mac https://github.com/Atishay8192261/Enzo "$D" && cd "$D" && git log -1 --oneline
pnpm install --frozen-lockfile && pnpm --filter @enzo/web build && cp -r clients/web/dist server/src/enzo/webapp
cd server && uv sync --locked -q
```

The branch is PR 484 plus this folder; it never merges. Close Atie's own Enzo on port 8787 the normal way: the
real way back needs that port. Open it again after. Ports 8787 and 8788 must be free (`lsof -nP -iTCP:8787 -iTCP:8788 -sTCP:LISTEN`).

## 2. Atie's part

1. On the app's Credentials page at GitHub, **New secret**. GitHub shows it once; the one in the `release` environment can't be read back.
   It is only for this test. Never paste it in a chat.
2. In the Terminal window that the Mac session opened with this command, paste it at the hidden prompt and press Return:

   ```bash
   cd "$HOME/EnzoTests/github/server" && uv run python ../github-test/try_github.py --repo OWNER/NAME --other NAME_OF_A_PRIVATE_REPO_NOT_GIVEN --model MODEL --brains "/path/to/the/local/brains.toml"
   ```

3. Do what the `>>>` lines say in the browser: one sign-in with one repository, then a second one on port 8788.
4. After `ATIE IS DONE HERE`: delete the test secret on the Credentials page (the one just made, not the older one).
   Wait for the end of the script first, because the asks may renew the sign-in.

The secret stays in that one program's memory. The script never prints it, writes it to no file, and checks that at the end.
The Mac session must not read the clipboard, or take a picture of the page while the secret shows.

`--brains`: the brains.toml of the local runs (real AI, local). Leave it out for ChatGPT from Monday 3:24 PM on (`--model gpt-luna`).
`--no-ai`: only the sign-in.

## 3. What proves it

| Line | Proves |
|---|---|
| the release check accepts the secret | GitHub answers as its documents say, so a release can check the secret |
| signed in / one click / repositories were chosen | the real pages, the real return to 127.0.0.1, PKCE and the secret |
| `HE SAW` | that the last page is "Signed in to Enzo", and the pages in between |
| GitHub renewed the sign-in | the secret works for renewing |
| still signed in after a restart, port 8788 | the saved sign-in, and the second address |
| the two asks, `READ IT` | real AI uses GitHub's own server with this sign-in, and never makes up a repository it can't see |

Paste the whole output on issue 129. If GitHub shows an error page instead, write down its words and the address up to the `?`.
Not covered: the terminal app's `/login github` (try it once by hand in that build), an organization that must approve, Safari.
