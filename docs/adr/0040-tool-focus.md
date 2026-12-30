# ADR 0040 — Only the tools a task needs; people recall only where it helps

- **Status:** Accepted (2026-11-30).
- **Spec:** §3 step 2 ("Load only the tools relevant to this task"), §5 (context), §6.4 (people),
  §7.2.1 (tools), §12.3 (approvals). Builds on ADR 0004 (loop), 0024 (compaction), 0028
  (helpers), 0032 (workflow steps), 0036 (people).

## Context

Every brain call carried every tool. Measured on a real gateway (o200k tokens, no connectors,
no desktop): 51 tools = **14,058 tokens** of schemas, on top of a 3,563-token system prompt, on
every call of every turn. GitHub (25 tools) and Google add more. Most turns use none or one or
two of them.

Ways to cut it, checked against the installed SDKs (`openai` 3.53, `anthropic` 2.9) and
OpenAI's tool-search guide (read 2026-11-30):

- **Pick tools per message** (a classifier or embeddings choose a subset): the tool list changes
  turn by turn, and tools sit at the front of the cached prefix for both providers, so every
  change re-writes the whole cache. It also guesses wrong silently: the brain never learns a tool
  exists.
- **Provider tool search** (`defer_loading: true` plus OpenAI `tool_search`, hosted or
  client-executed, `gpt-5.4`+; Anthropic `tool_search_tool_*` / `tool_reference`): loaded tools
  are injected at the end of the context, so the cache holds. But it exists only on some models
  of two providers (not Kimi or Grok via `OpenAIBrain`), and cannot be checked live here.
- **OpenAI `allowed_tools`**: keeps every schema in the prompt (cache-friendly, no savings).

## Decision

1. **A core set, plus toolboxes the brain loads by name** (`enzo.tools.focus`). `Tool.toolbox`
   names its toolbox (None: core). The core, offered on every call: `web_search`, `read_page`,
   `remember`, `forget`, `search_memory`, `search_past_chats`, `remind`, `finish_task` (a
   scheduled run's note asks for it), `use_skill`, `read_stored_output`, `view_image` (both
   named by notes Enzo itself writes), and `load_tools`: **3,582 tokens**, 75% less.
   Toolboxes: files (with `run_command`), schedule, goals, people, browser, computer, privacy,
   watches, helpers, workflows; a connector's tools are the toolbox of its group (github, google).
   The gateway test pins the core list, so a new tool lands in a toolbox unless it truly belongs
   in every call.
2. **`load_tools` carries the catalog**: each toolbox, what it is for, and its tools' names
   (like an OpenAI namespace's description), so the brain knows every tool exists and which
   toolbox holds it. The system prompt says to load before saying a tool is missing.
   A connector whose account is not connected is listed too, with its sign-in command
   (2026-12-26): unnamed, a real AI asked to email someone opened the computer's Mail app
   instead and never said that Gmail was not connected.
3. **Stable for the cache.** The offered list is: core in registry order, `load_tools`, then the
   loaded toolboxes in load order. What a chat loaded is read back from the `load_tools` results
   in the messages sent (no new table, no migration), so it stays loaded turn after turn and the
   list changes only when a toolbox is added: one cache re-write per load per chat. A summary of
   older turns (ADR 0024) rebuilds the prompt anyway; loads it replaced are dropped then, so a
   long-lived chat does not end up with everything loaded.
4. **A tool not offered never runs.** The loop gates and runs each reply's calls against exactly
   what that reply was offered (`ToolRegistry.offering`): any other tool is refused before its
   check or approval, with the exact call to make ("Call load_tools with toolboxes ["files"]
   first"). A loaded tool is the same tool: approvals, `prepare`, the outbound check are
   unchanged. A call made in the same reply as its load waits for the next reply.
5. **Workflow steps** (ADR 0032) keep their allowlist: `ToolRegistry.only` clears toolboxes, so
   a step is offered all of its tools directly and never loads.
6. **Evals** (suite v3): the fingerprint covers the toolboxes; the scripted agent loads what a
   step needs from the catalog, as a model must. A real-model run measures that too.
7. **Provider tool search, Claude (built, off by default).** With `tool_search = true` on a
   Claude brain in `brains.toml`, every toolbox tool is also sent, with `defer_loading: true`,
   sorted by name after the core tools: one tool list whatever the chat loaded. A successful
   `load_tools` result is sent as `tool_reference` blocks for the tools it loaded (custom
   client-side search, platform docs read 2026-12-18), so the API puts their definitions in
   place there and the cached prefix is never re-written. The gate is unchanged: a deferred tool
   whose toolbox is not loaded is still refused. Any other brain, a fallback included, gets the
   same list as before, and a deferred tool is not counted in the prompt until loaded. Off until
   checked live with a real key (none here).
8. **Provider tool search, OpenAI (built, off by default).** With `tool_search = true` on an
   OpenAI GPT brain (`gpt-5.4`+, API key; not the plan route), `load_tools` is sent as a
   client-run `tool_search` tool and toolbox tools are not sent at all. The model's
   `tool_search_call` becomes a `load_tools` call; its result goes back as a
   `tool_search_output` that holds the loaded tools' definitions (none, plus a developer note
   with the reason, if the load failed). The API adds those tools at the end of the context, so
   the tool list and the cached prefix never change (platform docs, stored copy read
   2026-12-15). A `load_tools` made earlier as a plain function call is answered as one. The
   gate is unchanged. Off until checked live with a real key (none here); loading the same
   toolbox twice is one thing to check then.

## People (ADR 0036 follow-ups)

8. **A known name adds to that person.** `note_person` with a name and no number used to be
   refused when Enzo knew someone by that name ("Enzo already knows someone called Priya"); a
   model naturally names "my sister Priya" again. Now the one person known by that name (or
   another name of theirs) is meant, unless the call disagrees with them: a different relation
   (by kind: "older sister" is a sister) or birthday may be a correction or someone else, so it
   is refused with the exact calls for each (`person=<n>` to correct, a fuller name for someone
   else), and nothing changes. Two people with that name: refused with both numbers. One
   relation and one birthday at a time, corrections replace: unchanged.
9. **People recall rides only where it helps**: the user's own messages (names, relations,
   meaning), and a helper's brief, with only the people it names. Scheduled runs, watches,
   reports coming back and workflow steps carry no one; the People.md hand-edit note also waits
   for the user's own message, so a background run never uses it up.

## Consequences

- About 10.5K fewer input tokens per brain call before connectors (more with GitHub/Google); a
  task that needs a toolbox costs one extra short step the first time in a chat, and one cache
  re-write.
- A model that ignores the catalog cannot use those tools; the refusal tells it what to do, and
  the evals measure it per brain.
