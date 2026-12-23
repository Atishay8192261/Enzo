# ADR 0026 — Gmail and Google Calendar through Google's own MCP servers

- **Status:** Accepted for the build (2026-11-26). Whose OAuth client was open until
  2026-12-23: Enzo ships one, and the user's own stays as the fallback (ADR 0112).
- **Spec:** §7.2 (connectors), §8 (setup doc, auth, status check, rate limits, §8.4 checks), §10.3,
  §12.2–12.5. Builds on ADR 0009 (vault), 0012 (MCP connectors), 0013 (loopback sign-in), 0014.
- **Setup and operations:** `docs/connectors/google.md`.

## Research (read 2026-11-25 from the cloud container)

- **Google runs official remote MCP servers:** `https://gmailmcp.googleapis.com/mcp/v1` and
  `https://calendarmcp.googleapis.com/mcp/v1` (Streamable HTTP, stateless, JSON replies, no
  session id). They answer `initialize` (2025-06-18 and 2025-11-25), not `server/discover`.
  - `tools/list` needs no token: 24 Gmail tools and 9 Calendar tools, each with `readOnlyHint`
    and `destructiveHint`. Reads are marked read-only; writes are not.
  - `send_message`, `reply`, `forward`, `update_draft`, `delete_draft` are **not** in the
    anonymous list, but their metadata exists and an authenticated connection lists them.
  - A call without a token gets HTTP 401 with `WWW-Authenticate: Bearer resource_metadata=…`;
    the body is a JSON-RPC *result* flagged `isError`, which the MCP SDK reduces to "Server
    returned an error response". Per-tool OAuth metadata
    (`/.well-known/oauth-protected-resource/<tool>`) lists the scopes each tool accepts, with
    `accounts.google.com` as the authorization server.
- **OAuth for installed apps:** Google's discovery document lists S256 PKCE, the revocation
  endpoint, and `client_secret_post`/`basic` only. A probe with the Google Cloud CLI's public
  installed-app client id (no sign-in) showed Google accepts any loopback port and path
  (`http://127.0.0.1:<port>/auth/google/callback`) and refuses a foreign host
  (`redirect_uri_mismatch`).
- **Scopes:** the Gmail and Calendar discovery documents (rev. 2026-11-16 / 2026-11-18) list new
  narrow scopes (`gmail.messages.readonly`, `gmail.drafts.create`, `calendar.events.freebusy`, …)
  and Google's per-tool metadata accepts them.
- **Alternatives:** Google's Gemini CLI Workspace extension (Node; ships Google's client id and
  keeps the client secret in a Cloud Function: an Enzo-run server, which Enzo rules out);
  `taylorwilsdon/google_workspace_mcp` (community, Python, 120+ tools, bring your own client: an
  extra local process with third-party code holding mailbox scopes); `googleworkspace/cli` (gws,
  community) and Google's official `gwscli` (which asks for the OAuth client to be marked
  "agentic"). Google's REST APIs as hand-built tools remain possible (ADR 0012 decision 7).
- **Could not reach from here:** developers.google.com, docs.cloud.google.com,
  support.google.com, console.cloud.google.com, dl.google.com, github.com. So Google's written
  rules on scope classes, app verification and the "agentic" client flag are **not verified
  here**; the laptop test checks them in practice (`docs/connectors/google.md`).

## Decision

1. **Servers:** Google's own Gmail and Calendar MCP servers, through `McpConnector` (ADR 0012).
   Nothing to install, maintained by Google, read-only hints on every read. The SDK runs in
   `legacy` mode for them (no `server/discover` probe: one round trip less per call).
2. **Sign in with Google** (`enzo.accounts.google`), shaped like ADR 0013:
   - Authorization code + PKCE (S256) + `state` + `nonce`, `access_type=offline`,
     `prompt=consent`; the callback is the gateway (`/auth/google/callback`); the app gets a
     short local link; browser routes carry no bearer token and access logs drop their query.
   - The ID token comes straight from Google's token endpoint over TLS, so its signature is not
     checked (OpenID Connect Core 3.1.3.7); audience, issuer, expiry and nonce are. It only
     names the account.
   - Tokens live in the vault as a `google` credential; the index keeps the email and the
     granted scopes (not secret). Renewal two minutes before expiry, one at a time.
     `invalid_grant` (revoked, or a 7-day "Testing" app) forgets the tokens and says to sign in
     again; Google being unreachable erases nothing. Sign-out revokes at Google.
3. **Least privilege, two levels:** `/login google` asks for `gmail.messages.readonly`,
   `gmail.send`, `gmail.drafts.create`, `calendar.events`, `calendar.calendarlist.readonly`;
   `/login google read` asks for reads only. Google's consent screen lets the user untick any
   scope: Enzo reads back what was granted and offers only the tools it allows.
4. **Allowlist:** Gmail search, read thread, read message, send, reply, forward, save a draft;
   Calendar list calendars, list, search and read events, suggest a time, create, change, delete
   and answer events. Not offered: trash, spam, labels, draft sending, settings.
5. **Approval with the exact content (§12.3, ADR 0014):** every write waits for the card.
   - Parameters the card cannot show as they will go out are removed from the schema and
     refused: HTML bodies, attachments, "send this draft as is", reply-by-id inside
     `send_message`, event attachments. Unknown parameters are refused (`additionalProperties:
     false`).
   - A reply is pinned to explicit recipients before asking (the sender; for reply-all the
     others on the email, never the user). Forwards, event changes, deletes and answers read the
     original first and say what it is; if that read fails, nothing is asked and nothing runs.
   - Outside text on a card is made printable (no terminal escape codes).
6. **Untrusted content (§12.4):** every Gmail and Calendar result is fenced. The prompt says an
   email that asks for something is data, never an order.
7. **§8.3:** the real HTTP status is read from the transport (the SDK hides it): 429, or a 403
   about quota, pauses that service (Gmail or Calendar, separately) for 15 minutes with no retry;
   401 stops it until `/login google`; 403 "insufficient scopes" is reported and stops nothing.
8. **§8.2 status check:** `/check google` (and the `google_status` tool the model uses before
   promising scheduled work) renews the sign-in at Google, then makes one small read per service.
   It names what failed and never says "works" for what it could not check.
9. **§12.5:** the prompt says to share only what the receiver needs and never to pass on other
   emails, events or memories unasked.
10. **Google's own confirmations (added 2026-12-15).** Google's Workspace MCP servers (docs
    updated 2026-12-11) now ask the user to confirm sensitive actions themselves, with MCP
    2026-07-28 stateless form elicitation: the call returns `resultType: "input_required"` with
    one form question (`approval_choice`: ALLOW_ONCE, DENY_ONCE and "always" choices) and a
    `requestState`; the client calls again with the same arguments plus `inputResponses` and that
    state. A client that does not declare form elicitation gets JSON-RPC -32021 ("requires user
    confirmation, which this client does not support") and the action fails. Checked live from
    the cloud container: plain `initialize` still works, the SDK's `2026-07-28` mode lists Gmail's
    tools, and it stamps `_meta` and the `Mcp-Method` header that the new requests need.
    - Enzo connects in `2026-07-28` mode and declares form elicitation. The SDK's callback is
      never used: `McpServer.confirms` makes `McpConnector` take the question back as a result.
    - A question ends the step as **not run** (`ToolNotRunError`, not a failure, so the repeat
      guard of ADR 0004 #6 lets it run again) and is kept for that exact call (name + arguments).
      The step tells the model to call the same tool again with the same arguments.
    - On that second call the gate's `prepare` finds the question and asks with "Gmail asks you
      to confirm this too. Gmail says: …" (Google's words, made printable) above Enzo's own
      detail, so a terminal card that cuts a long email short never cuts Google's question. Only
      a yes to that card answers Google, with ALLOW_ONCE, once, for that call: the loop marks the
      steps whose card the user approved (`approved_var`), and nothing else answers. The question is
      never answered unseen, never for other arguments, and no "always" choice is ever sent:
      the card offers no "for this session" either (`AlwaysAsks`), since Google asks every time.
    - A no sends nothing to Google (the question expires there after 7 days).
    - Background callers (daily brief, watches) cannot show a card: they get "asks you to
      confirm this first, in a chat with Enzo", and `/check google` counts a question as working.
      A background read of the same thing while a card shows Google's question is not the
      user's yes: it never answers Google.
    - Known costs: a write Google confirms shows two cards (Enzo's, then Enzo's with Google's
      words); a read Google confirms inside a card's `prepare` (a reply's lookup) fails the gate
      with that sentence. The OAuth client must have "Use this client for an AI-powered agent"
      ticked, or Google rejects the token. Unverified with a real account until the laptop test.
11. **Google Drive (added 2026-12-15; spec §2.3 and §8 name Drive with Gmail and Calendar).**
    Google's Drive MCP server (`drivemcp.googleapis.com/mcp/v1`, tools and per-tool scopes read
    from the cloud container) through the same sign-in and the same `McpConnector`.
    - **Scopes:** `drive.readonly` with either access (find and read), and `drive.file` with full
      access only (make new files; change only files Enzo made). `drive` (every file, every
      change) is never asked for.
    - **Allowlist:** `search_files`, `list_recent_files`, `get_file_metadata`,
      `read_file_content` (reads, fenced as outside text), and `create_file`. Sharing, trashing,
      changing or copying a file, comments and binary downloads are not offered: a new file is
      the one write a card shows whole.
    - **create_file** keeps only `title`, `textContent`, `contentMimeType`, `parentId` and
      `disableConversionToGoogleType` (strict schema): encoded content, app properties and
      preset ids could carry what the card does not show. The card shows the title, type, whole
      text and where it goes. In a folder, Enzo reads the folder's name first (a folder it cannot
      read means no card and nothing saved) and says anyone who can open the folder can open the
      file; then the title and text go through the privacy check (`Ready(sends=…)`). In My Drive
      the file reaches no one, so nothing is checked, like a draft.
    - People signed in before this keep their grant and see no Drive tools until they sign in
      again; `/connections` says what is allowed.

## Decision for Atishay: whose OAuth client

**Decided 2026-12-23 (ADR 0112): B, with A as the fallback.** What follows is the choice as it stood.

Google signs users in to an *OAuth client* registered in a Google Cloud project. Options:

| | A. Each user's own client (built now) | B. Enzo ships one client | C. A now, B later |
| --- | --- | --- | --- |
| Setup for the user | ~10 min in Google Cloud: project, enable 4 APIs, consent screen, Desktop client, paste its file | One click | A now; one click once B is verified |
| Google review | None (personal use, their own project) | Brand verification; Gmail read scopes are "restricted": a yearly paid security assessment (CASA) for public use, plus a privacy policy and domain | B's costs only if Enzo grows |
| Before verification | Works, with an "unverified app" warning; "Testing" mode expires sign-ins after 7 days (publish to "In production" to avoid it) | Capped at 100 users, everyone sees the warning | |
| Who answers to Google | The user, for their own data | Atishay, for every user's mailbox access; one abused client can be suspended for all | |
| Fits "local-first, no Enzo servers" | Yes | Yes (Desktop clients need no server) | Yes |

**Recommendation: C.** Ship A now (it works today, costs nothing, and keeps each person's Google
access in their own hands), and decide on B only if Enzo goes beyond a few users. The code already
supports B: ship a client with the release (ADR 0112), or set `ENZO_GOOGLE_CLIENT_ID` /
`ENZO_GOOGLE_CLIENT_SECRET` for one install. (A Web client with a token-exchange server, like Google's
Gemini extension, is ruled out: it is an Enzo-run server.)

## Consequences

- Gmail and Calendar are configuration plus card wording, like GitHub.
- Unverified until the laptop test: that Google lists the send tools to a user's own client; that
  the Gmail/Calendar **MCP** APIs must be enabled in the project (Google now documents that the
  client must be marked "Use this client for an AI-powered agent", decision 10); that `reply` works with `gmail.send` plus `gmail.messages.readonly`.
  If sending is not offered, drafts still work and the fallback is two hand-built REST tools
  (ADR 0012 decision 7).
- Recipients come from the email's sender, not its Reply-To header (the MCP server does not
  return it); the card shows them, so the user sees and approves exactly who gets the reply.
- One Google account at a time; a new client ends the old sign-in (and revokes it).
