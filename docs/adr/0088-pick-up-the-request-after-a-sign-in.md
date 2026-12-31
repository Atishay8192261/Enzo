# ADR 0088 — Pick up the request after a sign-in

- **Status:** Accepted (2026-12-17).
- **Spec:** §3 (the turn), §8.2 (accounts), §12.3 (approvals).
- **Builds on:** ADR 0026 (Sign in with Google), 0012 (GitHub), 0028 (a turn Enzo starts on its own), 0084 (apps read the chat again after an event).

## Context

A reply that needs an account the user has not connected ends with a hint ("connect Gmail first: /login google read",
"GitHub is not connected: run /login github") and stops. After signing in, the user has to ask again. OpenClaw carries on
by itself. What the code looks like today:

- **Where the hint comes from.** It is the text of a failed tool call, never something the brain makes up: a connector error
  (`github.py` "GitHub is not connected: run /login github", `connectors/mcp.py` "rejected the sign-in or token: reconnect
  with /login google") or a refused workflow ("connect it first (/login google read)", `workflows/runner.py`). The registry
  turns each into a `ToolOutcome` with `status != "ok"` and a JSON `ToolError` body. A connector that is not connected
  has no tools at all, so the structured sign-in command in a failed call is the only deterministic signal; a brain that
  says "connect Gmail" on its own is not one.
- **How a turn ends.** `agent/loop.py` returns a `TurnOutcome` (`stop`, `tool_outcomes`); `ConversationService._drive` saves
  it and tells the turn hooks. The hooks hear only the stop reason, so a new `add_finished` listener also gets the chat, the
  user's words and the origin.
- **Where a sign-in completes.** `AccountsService` calls its `on_change` listeners with the provider after Google's callback
  (`GoogleSignIn._complete`) and after a GitHub token is saved (`connect_api_key`), and also on a disconnect. `Connectors.changed`
  already listens to reload the tools.
- **How the server runs a turn alone.** `ConversationService.send(chat, text, meta, origin=..., background=True)`: scheduled
  tasks, watches and helpers' handoffs all do it, and each tells open apps with an event on the `Bus` (`GET /events`).
  The apps' `reminded` handler reads the chat again on a `helper` event whose `conversation_id` is the chat on screen (the
  handoff review's event).

## Decisions

1. **The signal is structured.** A turn is waiting for a sign-in when it stopped with `final_answer`, its *last* tool call
   failed (`status != "ok"`) and that error contains `/login google` or `/login github`. A successful result that mentions
   the command (an email), a turn that went on after the failure, and a turn that ended waiting for an approval do not count.
   No model is asked.
2. **Where it is kept: in memory.** `SignInResume` (`enzo/signin.py`) keeps one pending request per chat: chat, the user's
   words, the provider and the time. A gateway restart forgets it. Persisting would need a table, a migration and clean-up for
   a request that is only worth 30 minutes, and the user can ask again; so no.
3. **Rules.** It runs once (the pending request is dropped before it runs, so a second sign-in finds nothing), only within 30
   minutes of the hint (`RESUME_WINDOW`; exactly 30 still counts), only in its own chat, only when the provider that signed
   in is the one the hint named. Any newer message in the chat (the `moved_on` hook) cancels it. Across chats only the most
   recent request for that provider runs; the others for that provider are dropped. Only the user's own turns arm it: a resumed turn that
   ends on the hint again, a scheduled run or a watch never does.
4. **When it fires.** After the connection is complete and its tools are loaded: `Connectors` runs `refresh` and then, when
   the account is connected, tells `SignInResume.signed_in(provider)`. A disconnect does not. Google and GitHub are the only
   providers with a hint today. Other keys (Tavily, Maps) are optional and say nothing like it.
5. **The resumed turn is an ordinary turn.** `service.send(chat, same_words, origin="signin", background=True)`, with a note for
   the brain that the user has now signed in. Approval cards, session rules, the privacy check and the stop button all apply
   unchanged; a send or a delete in the resumed turn still waits for a yes. A chat that is busy or gone drops the request.
6. **What clients show.** The message is saved with a new origin, `signin` (migration 0036 widens the check). Apps show it as
   one line, "Signed in. Carrying on with your request", not as the user typing twice (one branch next to the watch and
   schedule ones in `@enzo/chat`). When the turn ends, the gateway publishes the same `helper` / `reported` event that a
   reviewed helper report uses, so every app on that chat reads it again and shows the answer. Nothing new in the SDK
   events and no new endpoint. The exports label it "Run again after sign-in".

7. **Pictures go with the words** (2026-12-18). `Pending` also keeps the ids of the images the user attached, read from the
   user message the turn answered (`images_of`: the last one with those words). The resumed turn sends them again with
   `images=`, so "find the mail about this receipt" with a photo works after the sign-in. A picture sent alone arms it too.
   A picture deleted since (`ImageNotFoundError`), or no brain that can see now (`CantSeeImagesError`), does not drop the
   request: the words run alone, and the note tells the brain the pictures are no longer available. Only ids are kept in
   memory, never image bytes.

8. **On the web, a button in place of the command** (2026-12-30). A reply that needs an account ended on "run /login google" in
   every app; typed on the web, that went to the brain as a message. The `done` event now names the account (`connect`), and
   the web shows the command as the words on its button ("Press Connect Google") with that button under the latest reply
   (`withoutLogin`, `ConnectHere`). The terminal is unchanged. A turn that called no tool may give the hint in its reply:
   the list of tools already tells the brain which account is missing. After a tool ran, a reply's words still arm nothing.
   Once the chat read a page, a mail or a file, its words name no account at all, since they may be theirs: on the web such a
   `/login` only opens Settings.
   **Update (2026-12-30):** the words on the page were changed, but not what the brain was told, and a small local model
   kept telling web users to run `/login google`. The brain now never reads the command on the web: in its list of toolboxes
   and in a tool's error it reads "press Connect Google under this reply" (`connect_words`). One place, by the app the
   message came from; tools go on saying it one way, and what is stored does not change. The terminal is as before. The same
   goes for Enzo's earlier replies, in this chat or in an older one that comes back as a note.

## Not built

- **Persisting a request across a restart.** See decision 2.
- **Streaming the resumed turn.** Open apps show it when it ends, as for a reviewed helper report.
- **Other providers.** Add a pattern to `HINT` when another sign-in gets a hint.
