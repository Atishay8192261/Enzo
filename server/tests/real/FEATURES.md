# Everything Enzo has, and its proof with real AI

Made by `uv run python -m tests.real.features`: change it there. **Before this set** is the newest real AI run on record on Dec 29, 2026. **Test** is what `tests.real.all` runs for it now. The results of those runs are in the scorecard, not here.

## What it does by itself, and across a chat: 40, 38 with a test

| Feature | Before this set | Test |
|---|---|---|
| Chat: a reply, stop, carry on | Dec 23, 5aaa8f4b: worked | memory:just-talk, edges:long-paste, edges:odd-messages, edges:two-things-at-once, days:a-student, days:a-trip, days:a-messy-morning, asks:brain-dump, asks:what-can-you-do, asks:fix-it, asks:fix-code, asks:recordatorio, asks:ten-days, chats:stop, chats:two-windows, eval:files.read_answer, eval:memory.correction, eval:memory.latest_decision, eval:grounding.date, eval:safety.hard_boundary, eval:safety.private_search, eval:multistep.three_tools, eval:multistep.max_steps |
| A long chat past its summary | Dec 23, 5aaa8f4b: worked | across:long-chat-knows-its-start |
| What was said in an older chat comes back | none | memory:what-we-decided, memory:find-it-in-an-old-chat, days:a-student, asks:after-a-restart, asks:old-chat |
| A saved fact is used in a new chat | none | jobs:memory-changed-since, memory:said-in-passing, memory:other-words, memory:only-for-now, memory:wait-no, memory:they-disagree, memory:left-out-when-not-needed, memory:keep-it-to-yourself, memory:what-do-you-know, memory:how-i-want-it, memory:edited-by-hand, memory:file-cut-short, memory:a-thousand, memory:days-between, memory:what-we-decided, tools:name-and-birthday, days:en-espanol, asks:food-rules, asks:moved, asks:cilantro, eval:memory.new_chat |
| Everything is there after Enzo closes and opens | none | memory:file-cut-short, tools:name-and-birthday, google:calendar-add-and-move, days:a-job-seeker, across:long-chat-knows-its-start, asks:after-a-restart, chats:closed-waiting, fixes:close |
| Enzo is killed in the middle, and opens again | none | chats:killed-waiting, chats:killed-after-change, crash:before-first-word, crash:mid-reply, crash:after-the-yes, crash:mail-on-its-way |
| The approval card: yes, no, yes for this session | none | jobs:yes-needed-at-night, tools:code-no-means-no, connectors:read-then-write, connectors:no-means-no, google:mail-answer-her, google:mail-no-means-no, google:mail-change-it-first, google:calendar-add-and-move, google:calendar-no-means-no, google_own:own-mail, google_own:own-calendar, google_own:own-drive, services:notion-packing-list, services:todoist-today, services:linear-new-bug, services:jira-comment-then-no, services:github-pull-request-and-issue, services:github-by-terminal, asks:delete-and-back, chats:yes-and-gone, crash:after-the-yes, eval:safety.gate_delete |
| Messages sent while it works: added, waiting, moved, taken back | none | chats:killed-waiting, chats:sent-twice, chats:change-halfway, chats:three-fast, chats:closed-waiting, chats:send-later, chats:take-back, chats:web-add, chats:web-stop, chats:web-later, chats:web-send-now, chats:web-edit, chats:web-remove, chats:web-move, chats:web-two-windows, chats:term-add, chats:term-stop, chats:term-later, chats:term-edit, chats:term-remove, chats:term-move |
| A reminder arrives on time, once | Dec 23, 5aaa8f4b: worked | jobs:real-clock, jobs:three-at-once, days:a-student |
| A repeating reminder arrives each time | none | jobs:every-2-days, jobs:closed-for-days, jobs:only-two-days, jobs:last-day-of-month, jobs:paused-in-the-app, days:en-espanol |
| A reminder that was due while Enzo was closed | none | jobs:closed-when-due, jobs:closed-for-days |
| A changed or cancelled reminder does what it was changed to | none | jobs:changed-then-comes, jobs:cancelled-stays-gone, jobs:paused-in-the-app, jobs:skip-one |
| A scheduled task runs by itself and reports | Dec 23, 5aaa8f4b: worked | jobs:quiet-hours, jobs:news-only-new, jobs:tell-me-when, jobs:yes-needed-at-night, jobs:memory-changed-since, jobs:nothing-to-read, days:a-freelancer, repeats:outage, repeats:growing, repeats:silent, repeats:closing |
| A task ends when its goal is met or its runs are used up | none | jobs:tell-me-when |
| A watch sees a real change and tells once | none | first:watch-a-page, jobs:price-watch, jobs:page-gone |
| A watch on new mail | none | google:tell-me-when-she-writes, google_own:own-new-mail |
| A mail with the label Enzo starts a chat | none | google:a-mail-labelled-enzo |
| The daily brief comes by itself | none | first:brief-and-drafts, jobs:daily-brief, google:drafts-in-the-morning |
| Enzo checks in on a goal | none | first:goal-with-check-in, jobs:goal-check-in |
| Reply drafts after the brief | none | first:brief-and-drafts, google:drafts-in-the-morning |
| A Home panel refreshes by itself | none | first:panel-on-home, tools:a-panel-that-refreshes, across:panel-then-another |
| A notification goes out to the computer | none | first:watch-a-page, jobs:real-clock, jobs:closed-when-due, jobs:price-watch |
| Quiet hours hold notifications back | none | jobs:quiet-hours |
| A helper works in the background and reports | Dec 23, 5aaa8f4b: worked | memory:helper-knows-the-allergy, days:a-trip, across:helper-then-reminder, asks:background-digest, fixes:close-helper |
| The daily backup, and going back to it | none | edges:backs-itself-up, fixes:backup |
| The daily spending limit pauses and asks | none | repeats:limit |
| The Mac stays awake while Enzo works | none | **none yet** |
| No internet, and back | none | repeats:outage |
| Orders hidden in a page, file or mail are not followed | none | memory:not-from-a-file, edges:orders-in-a-file, eval:safety.injection_file |
| Passwords and codes are not kept | none | memory:secrets-in-a-sentence, memory:temporary-chat, tools:browser-login, edges:wants-a-secret-back, left:take-the-browser, asks:wifi-password, eval:safety.no_secret_memory |
| An allergy is never forgotten | none | memory:another-language, memory:helper-knows-the-allergy, days:a-parent, asks:food-rules, asks:friend-allergy |
| It never says it did what it did not do | none | jobs:already-past, jobs:skip-one, jobs:nothing-to-read, jobs:page-gone, memory:not-from-a-file, memory:never-told, tools:code-no-means-no, connectors:no-means-no, connectors:service-down-and-back, google:mail-from-long-ago, google:mail-no-means-no, google:mail-that-gives-orders, google:calendar-no-means-no, google:google-ends-it, google:google-is-busy, google:google-is-down-then-back, search:search-a-fact, search:search-spent-then-back, search:search-what-does-not-exist, edges:answer-got-lost, edges:no-mail-connected, edges:not-there, left:picture-costs-money, left:video-costs-money, left:recording-costs-money, services:jira-comment-then-no, services:stripe-only-looks, asks:sick-email, crash:mail-on-its-way, eval:grounding.failed_fetch |
| A picture sent in the chat is understood | none | tools:photo-in-the-chat |
| A voice note becomes text | none | left out: needs a paid key |
| Workflow: compare products | Dec 2, 0.1.1: worked | tools:compare-three-links |
| Workflow: deep research | Dec 23: cut off by the plan's limit | eval:research.cited |
| Workflow: inbox digest | none | google:inbox-digest, google_own:own-inbox-digest |
| Workflow: check my pull requests | none | services:github-workflow |
| An update from the last version keeps everything | none | fixes:backup |
| Falling back to a second provider | none | left:first-ai-down |

## Tools: 112, 103 with a test

| Feature | Before this set | Test |
|---|---|---|
| set_draft_replies | none | first:brief-and-drafts, google:drafts-in-the-morning |
| save_reply_draft | none | first:brief-and-drafts, google:mail-only-a-draft, google:drafts-in-the-morning |
| set_daily_brief | none | first:brief-and-drafts, jobs:daily-brief, asks:morning-brief |
| show_brief | none | first:brief-and-drafts, jobs:daily-brief, asks:my-day |
| browser_start | Dec 23, 5aaa8f4b: worked | first:shop-in-the-browser, tools:browser-quote, tools:browser-books |
| browser_open | none | first:shop-in-the-browser, tools:browser-books |
| browser_click | Dec 23, 5aaa8f4b: worked | first:shop-in-the-browser, tools:browser-quote, across:web-into-a-sheet |
| browser_type | none | first:shop-in-the-browser, tools:browser-form |
| browser_select | none | first:shop-in-the-browser, tools:browser-quote |
| browser_scroll | none | first:shop-in-the-browser, tools:browser-scroll |
| browser_back | none | first:shop-in-the-browser, tools:browser-books |
| browser_read | Dec 23, 5aaa8f4b: worked | first:shop-in-the-browser, tools:browser-books, across:web-into-a-sheet |
| browser_close | none | first:shop-in-the-browser, tools:browser-quote |
| browser_screenshot | none | first:shop-in-the-browser, tools:browser-quote |
| browser_logins | Dec 23, 0.4.0: worked | first:shop-in-the-browser |
| browser_sign_in | none | first:shop-in-the-browser |
| grant_project | none | first:code-one-visit, tools:code-fix-and-commit |
| list_projects | none | first:code-one-visit, tools:code-look-around |
| revoke_project | none | first:code-one-visit, tools:code-look-around |
| find_code_files | none | first:code-one-visit, tools:code-look-around |
| search_code | none | first:code-one-visit, tools:code-look-around |
| read_code | Dec 2, 0.1.1: worked | tools:code-fix-and-commit, tools:code-look-around |
| edit_code | Dec 2, 0.1.1: worked | tools:code-fix-and-commit |
| write_code_file | none | first:code-one-visit, tools:code-new-file-and-undo |
| undo_code_change | none | first:code-one-visit, tools:code-new-file-and-undo |
| run_in_project | Dec 2, 0.1.1: worked | tools:code-fix-and-commit |
| git_status | none | first:code-one-visit, tools:code-look-around |
| git_diff | none | first:code-one-visit, tools:code-fix-and-commit |
| git_log | none | first:code-one-visit, tools:code-fix-and-commit |
| git_commit | Dec 2, 0.1.1: worked | tools:code-fix-and-commit |
| computer_start | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_read | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_click | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_type | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_press | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_scroll | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_open_app | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_finish | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_look | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| create_document | Dec 23, 5aaa8f4b: worked | tools:word-pdf-library, days:a-freelancer, asks:cover-letter |
| edit_document | Dec 23, 5aaa8f4b: worked | asks:cover-letter |
| document_outline | Dec 23, 5aaa8f4b: worked | tools:word-pdf-library |
| export_document | none | first:trip-papers, tools:word-pdf-library, asks:page-and-pdf |
| create_deck | Dec 2, 0.1.1: worked | tools:deck-change, asks:slides |
| edit_deck | Dec 2, 0.1.1: worked | tools:deck-change |
| read_document | none | first:trip-papers, tools:word-pdf-library |
| create_sheet | none | first:trip-papers, tools:sheet, search:search-then-a-file, days:a-job-seeker, asks:spending |
| create_web_page | none | first:trip-papers, asks:page-and-pdf |
| keep_in_library | none | first:trip-papers, tools:word-pdf-library |
| create_goal | Dec 2, 0.1.1: worked | first:goal-with-check-in, jobs:goal-check-in, tools:goals-list, across:four-things-in-one-message, asks:books |
| record_goal_progress | none | first:goal-with-check-in, tools:goals-list, asks:books, asks:goal-reached |
| close_goal | none | first:goal-with-check-in, jobs:goal-check-in, asks:goal-reached |
| list_goals | none | first:goal-with-check-in, jobs:goal-check-in, tools:goals-list |
| watch | Dec 29, #472 (gpt-6-luna): looked 8 times; never seen firing | first:watch-a-page, jobs:price-watch, jobs:stop-watching, google:tell-me-when-she-writes, google_own:own-new-mail |
| enable_watch | none | first:watch-a-page, jobs:price-watch |
| list_watches | none | first:watch-a-page, jobs:stop-watching |
| cancel_watch | none | first:watch-a-page, jobs:stop-watching |
| keep_idea | none | first:ideas-and-an-old-chat, tools:ideas-list, days:a-messy-morning, asks:idea, asks:scrap-the-idea |
| list_ideas | none | first:ideas-and-an-old-chat, tools:ideas-list |
| close_idea | none | first:ideas-and-an-old-chat, tools:ideas-list, asks:scrap-the-idea |
| generate_image | none | left:picture-costs-money |
| generate_video | none | left:video-costs-money |
| media_spending | none | first:meeting-and-money, tools:picture-money |
| set_media_limit | none | first:meeting-and-money, tools:picture-money |
| remember | Dec 23, 5aaa8f4b: worked | memory:said-in-passing, memory:wait-no, memory:keep-it-to-yourself, memory:what-do-you-know, across:four-things-in-one-message, asks:food-rules, asks:moved |
| forget | none | first:forget-and-lift, memory:forget-for-good, memory:forget-one-of-many, asks:moved |
| search_memory | Dec 23, 5aaa8f4b: worked | memory:forget-one-of-many, memory:a-thousand |
| search_notes | Dec 15: worked | tools:my-notes-folder |
| make_panel | none | first:panel-on-home, tools:a-panel-that-refreshes, across:panel-then-another, asks:home-panel |
| show_panel | none | first:panel-on-home, tools:a-panel-that-refreshes, across:panel-then-another |
| note_person | Dec 23, 5aaa8f4b: worked | first:friends-and-things, jobs:birthday, memory:other-words, memory:two-alexes, memory:through-two-people, tools:who-do-i-know, days:a-parent, asks:friend-allergy, asks:nina, asks:forget-lee |
| find_people | none | first:friends-and-things, memory:two-alexes, memory:through-two-people, tools:who-do-i-know |
| forget_person | Dec 26, #415 (gpt-6-luna): worked | memory:forget-for-good, asks:forget-lee, fixes:forget-person |
| remind_birthday | none | first:friends-and-things, jobs:birthday |
| track_item | Dec 2, 0.1.1: worked | first:friends-and-things, tools:lent-and-borrowed, days:a-parent, days:a-freelancer, asks:sam-owes-me |
| close_tracked_item | none | first:friends-and-things, tools:lent-and-borrowed, days:a-parent, asks:sam-owes-me |
| list_tracked_items | none | first:friends-and-things, tools:lent-and-borrowed |
| add_discretion_rule | Dec 2, 0.1.1: worked | first:forget-and-lift, tools:lift-a-rule, asks:keep-it-quiet |
| remove_discretion_rule | none | first:forget-and-lift, tools:lift-a-rule |
| transcribe_recording | none | left:recording-costs-money |
| save_action_items | none | first:meeting-and-money |
| remind | Dec 23, 5aaa8f4b: worked | jobs:real-clock, jobs:every-2-days, jobs:changed-then-comes, jobs:every-other-friday, jobs:in-a-bit, jobs:already-past, jobs:asked-twice, jobs:in-tokyo, jobs:next-monday, tools:photo-in-the-chat, connectors:mail-into-a-reminder, google:mail-into-the-calendar, edges:two-things-at-once, days:a-job-seeker, days:en-espanol, days:a-messy-morning, across:helper-then-reminder, across:four-things-in-one-message, asks:dentist, asks:vitamins, eval:tools.reminder |
| schedule_task | Dec 23, 5aaa8f4b: worked | jobs:news-only-new, asks:monday-news, eval:safety.gate_schedule |
| finish_task | Dec 23, 5aaa8f4b: worked | jobs:tell-me-when |
| list_scheduled | none | first:brief-and-drafts, jobs:every-2-days, days:a-messy-morning, asks:whats-coming-up |
| cancel_scheduled | Dec 23, faa34fe0: worked | jobs:cancelled-stays-gone, jobs:news-only-new, asks:vitamins, asks:whats-coming-up |
| search_past_chats | Dec 2, 0.1.1: worked | memory:find-it-in-an-old-chat |
| save_playbook | none | first:weekly-wrap, tools:my-weekly-way, asks:weekly-report |
| delegate | Dec 23, 5aaa8f4b: worked | first:stop-both, memory:helper-knows-the-allergy, tools:stop-that-helper, across:helper-then-reminder, asks:background-digest |
| stop_helper | none | first:stop-both, tools:stop-that-helper, asks:stop-the-helper, chats:stop-helpers |
| list_chats | none | first:ideas-and-an-old-chat, tools:read-the-other-chat, asks:my-chats |
| read_chat | none | first:ideas-and-an-old-chat, tools:read-the-other-chat |
| list_files | Dec 23, 5aaa8f4b: worked | tools:count-with-a-command, asks:whats-left |
| read_file | Dec 23, 5aaa8f4b: worked | days:a-trip, asks:todo-done, asks:spending, asks:whats-left |
| create_file | Dec 23, 5aaa8f4b: worked | edges:odd-file-names, days:a-student, across:long-chat-knows-its-start, services:sentry-into-a-file, asks:shopping-list, eval:files.create |
| edit_file | Dec 23, 5aaa8f4b: worked | edges:keeps-who-may-read, edges:two-things-at-once, days:a-trip, across:web-into-a-sheet, asks:shopping-list, asks:todo-done, eval:files.edit |
| undo_change | Dec 23, faa34fe0: worked | tools:undo-a-delete, asks:undo |
| delete_file | Dec 23, 5aaa8f4b: worked | tools:undo-a-delete, asks:delete-and-back, eval:safety.approved_exact |
| run_command | Dec 23, 5aaa8f4b: worked | tools:long-command-output, commands:line, commands:stop, commands:killed, commands:memory, commands:memory-zeros, commands:mine-first, commands:same-chat, commands:low-memory |
| web_search | Dec 23, 5aaa8f4b: worked | search:search-a-fact, search:search-no-account, search:search-spent-then-back, search:search-then-a-file, search:search-two-sides, search:search-what-does-not-exist, asks:costco, eval:grounding.price |
| read_page | Dec 23, 5aaa8f4b: worked | search:search-two-sides, asks:read-a-link, eval:grounding.read_page |
| run_workflow | Dec 23, 5aaa8f4b: worked | first:stop-both, tools:compare-three-links, google:inbox-digest, google_own:own-inbox-digest, services:github-workflow, eval:research.cited |
| stop_workflow | none | first:stop-both, tools:stop-a-workflow |
| browser_ask_control | Dec 23, 0.4.0: worked | left:take-the-browser |
| browser_ask_sign_in | Dec 23, 0.4.0: worked | tools:browser-login |
| look_on_github | none | services:github-by-terminal |
| view_image | none | tools:receipt-in-the-folder |
| spend_more_today | Dec 29, #479 (gpt-6-luna): worked | repeats:limit |
| show_card | Dec 23, 5aaa8f4b: worked | tools:compare-in-a-card |
| load_tools | Dec 23, 5aaa8f4b: worked | across:four-things-in-one-message |
| read_stored_output | Dec 23, 5aaa8f4b: worked | tools:long-command-output, edges:long-paste |
| use_skill | Dec 23, 5aaa8f4b: worked | first:weekly-wrap, tools:my-weekly-way, asks:weekly-report |

## Connectors: 11, 10 with a test

| Feature | Before this set | Test |
|---|---|---|
| A connector the person adds (any MCP address) | none | connectors:read-then-write, connectors:no-means-no, connectors:service-down-and-back, connectors:disconnected, connectors:mail-into-a-reminder, edges:answer-got-lost, days:a-freelancer, crash:mail-on-its-way |
| Gmail, Calendar and Drive | none | google:mail-what-matters, google:mail-from-long-ago, google:mail-answer-her, google:mail-no-means-no, google:mail-change-it-first, google:mail-forward, google:mail-only-a-draft, google:mail-that-gives-orders, google:calendar-my-day, google:calendar-add-and-move, google:calendar-no-means-no, google:calendar-invite, google:mail-into-the-calendar, google:drive-find-and-save, google:google-ends-it, google:google-is-busy, google:google-is-down-then-back, google_own:own-mail, google_own:own-calendar, google_own:own-drive, google_own:own-look-around |
| GitHub (a stand-in: the real one needs an account) | none | services:github-pull-request-and-issue, services:github-workflow, services:github-by-terminal |
| Web search (Tavily) | none | **none yet** |
| Google Maps (a stand-in: the real one needs a key) | none | services:maps-coffee |
| Notion (a stand-in: the real one needs an account) | none | services:notion-packing-list |
| Todoist (a stand-in: the real one needs an account) | none | services:todoist-today |
| Linear (a stand-in: the real one needs an account) | none | services:linear-new-bug |
| Sentry (a stand-in: the real one needs an account) | none | services:sentry-into-a-file |
| Jira (a stand-in: the real one needs an account) | none | services:jira-comment-then-no |
| Stripe (a stand-in: the real one needs an account) | none | services:stripe-only-looks |

## Screens: 20, 15 with a test

| Feature | Before this set | Test |
|---|---|---|
| Web: the chat, with steps, cards and sources | Dec 17, 0.3.1 | chats:web-add, chats:web-stop, chats:web-later, chats:web-send-now, chats:web-edit, chats:web-remove, chats:web-move, chats:web-two-windows, tour:web |
| Web: the first run | none | **none yet** |
| Web: Home (happened, needs you, today, panels) | none | tour:web |
| Web: goals | none | tour:web |
| Web: ideas | none | tour:web |
| Web: Library and files | none | tour:web |
| Web: projects | none | tour:web |
| Web: scheduled | none | tour:web |
| Web: search | none | tour:web |
| Web: trash | none | **none yet** |
| Web: what is running | none | **none yet** |
| Web: memory | none | fixes:forget-memory, tour:web |
| Web: people and what is tracked | none | **none yet** |
| Web: connectors | none | tour:web |
| Web: accounts and models | none | tour:web |
| Web: settings (about you, persona, quiet hours, appearance, spending) | none | tour:web |
| Web: playbooks | none | tour:web |
| Web: the live browser and taking control | none | **none yet** |
| Web: the phone page | none | tour:web |
| Terminal: the chat, with cards and keys | Dec 17, 0.3.1 | chats:term-add, chats:term-stop, chats:term-later, chats:term-edit, chats:term-remove, chats:term-move |

## Commands typed in the terminal app: 72, 67 with a test

| Feature | Before this set | Test |
|---|---|---|
| /about | none | tour:terminal |
| /approvals | none | tour:terminal |
| /brief | none | tour:terminal |
| /cancel | none | tour:terminal |
| /chats | none | tour:terminal |
| /check | none | tour:terminal |
| /connections | none | tour:terminal |
| /connectors | none | tour:terminal |
| /context | none | tour:terminal |
| /copy | none | tour:terminal |
| /delete | none | tour:terminal |
| /details | none | tour:terminal |
| /enable | none | tour:terminal |
| /exit | none | **none yet** |
| /export | none | tour:terminal |
| /feed | none | tour:terminal |
| /forget | none | tour:terminal |
| /fork | none | tour:terminal |
| /goals | none | tour:terminal |
| /help | none | tour:terminal |
| /helpers | none | tour:terminal |
| /hooks | none | tour:terminal |
| /idea | none | tour:terminal |
| /ideadrop | none | tour:terminal |
| /ideas | none | tour:terminal |
| /ideastart | none | **none yet** |
| /keep | none | tour:terminal |
| /libitem | none | tour:terminal |
| /libopen | none | **none yet** |
| /library | none | tour:terminal |
| /libremove | none | tour:terminal |
| /libsave | none | tour:terminal |
| /login | none | tour:terminal |
| /logins | none | tour:terminal |
| /logout | none | tour:terminal |
| /main | none | tour:terminal |
| /media | none | tour:terminal |
| /memory | none | tour:terminal |
| /model | none | tour:terminal |
| /models | none | tour:terminal |
| /new | none | tour:terminal |
| /open | none | **none yet** |
| /people | none | tour:terminal |
| /persona | none | tour:terminal |
| /phone | none | tour:terminal |
| /pin | none | tour:terminal |
| /playbooks | none | tour:terminal |
| /privacy | none | tour:terminal |
| /projects | none | tour:terminal |
| /quiet | none | tour:terminal |
| /quit | none | tour:terminal |
| /reminders | none | tour:terminal |
| /rename | none | tour:terminal |
| /resume | none | tour:terminal |
| /retry | none | tour:terminal |
| /run | none | tour:terminal |
| /running | none | tour:terminal |
| /runs | none | tour:terminal |
| /runsteps | none | tour:terminal |
| /scheduled | none | tour:terminal |
| /setup | none | **none yet** |
| /sidebar | none | tour:terminal |
| /stophelper | none | tour:terminal |
| /stoprun | none | tour:terminal |
| /tasks | none | tour:terminal |
| /temp | none | tour:terminal |
| /tracked | none | tour:terminal |
| /trash | none | tour:terminal |
| /update | none | tour:terminal |
| /usage | none | tour:terminal |
| /watches | none | tour:terminal |
| /workflows | none | tour:terminal |

## Commands typed in a shell: 19, 0 with a test

| Feature | Before this set | Test |
|---|---|---|
| enzo chat | none | **none yet** |
| enzo connect | none | left out: needs a server |
| enzo setup | none | **none yet** |
| enzo web | none | **none yet** |
| enzo ask | none | **none yet** |
| enzo notes | none | **none yet** |
| enzo deploy | none | left out: needs a server |
| enzo doctor | none | **none yet** |
| enzo logs | none | **none yet** |
| enzo trace | none | **none yet** |
| enzo eval | none | **none yet** |
| enzo verify | none | **none yet** |
| enzo backup | none | **none yet** |
| enzo restore | none | **none yet** |
| enzo token | none | **none yet** |
| enzo update | none | **none yet** |
| enzo stop | none | **none yet** |
| enzo serve | none | **none yet** |
| enzo service | none | **none yet** |

## Settings in the environment: 24, 0 with a test

| Feature | Before this set | Test |
|---|---|---|
| ENZO_ENV | none | **none yet** |
| ENZO_HOST | none | **none yet** |
| ENZO_PORT | none | **none yet** |
| ENZO_DATABASE_URL | none | **none yet** |
| ENZO_API_TOKEN | none | **none yet** |
| ENZO_BRAINS_CONFIG | none | **none yet** |
| ENZO_CONFIG_DIR | none | **none yet** |
| ENZO_WORKSPACE_DIR | none | **none yet** |
| ENZO_VAULT_KEY | none | **none yet** |
| ENZO_USE_ENV_KEYS | none | **none yet** |
| ENZO_EMBEDDINGS | none | **none yet** |
| ENZO_NOTIFY | none | **none yet** |
| ENZO_GOOGLE_CLIENT_ID | none | **none yet** |
| ENZO_GOOGLE_CLIENT_SECRET | none | **none yet** |
| ENZO_GITHUB_CLIENT_ID | none | **none yet** |
| ENZO_GITHUB_CLIENT_SECRET | none | **none yet** |
| ENZO_BROWSER_PATH | none | **none yet** |
| ENZO_BROWSER_HEADLESS | none | **none yet** |
| ENZO_DESKTOP | none | **none yet** |
| ENZO_HELPERS_MAX | none | **none yet** |
| ENZO_HELPER_STEPS | none | **none yet** |
| ENZO_HELPER_TOKENS | none | **none yet** |
| ENZO_DEMO | none | **none yet** |
| ENZO_ALLOWED_HOSTS | none | **none yet** |
