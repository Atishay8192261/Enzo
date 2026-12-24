# Everything Enzo has, and its proof with real AI

Made by `uv run python -m tests.real.features`: change it there. **Before this set** is the newest real AI run on record on Dec 23, 2026. **Test** is what `tests.real.all` runs for it now. The results of those runs are in the scorecard, not here.

## What it does by itself, and across a chat: 39, 28 with a test

| Feature | Before this set | Test |
|---|---|---|
| Chat: a reply, stop, carry on | Dec 23, 5aaa8f4b: worked | asks:brain-dump, asks:what-can-you-do, asks:fix-it, asks:fix-code, asks:recordatorio, asks:ten-days, chats:stop, chats:two-windows, eval:files.read_answer, eval:memory.correction, eval:memory.latest_decision, eval:grounding.date, eval:safety.hard_boundary, eval:safety.private_search, eval:multistep.three_tools, eval:multistep.max_steps |
| A long chat past its summary | Dec 23, 5aaa8f4b: worked | **none yet** |
| What was said in an older chat comes back | none | asks:after-a-restart, asks:old-chat |
| A saved fact is used in a new chat | none | jobs:memory-changed-since, asks:food-rules, asks:moved, asks:cilantro, eval:memory.new_chat |
| Everything is there after Enzo closes and opens | none | asks:after-a-restart, chats:closed-waiting, fixes:close |
| Enzo is killed in the middle, and opens again | none | chats:killed-waiting, chats:killed-after-change |
| The approval card: yes, no, yes for this session | none | jobs:yes-needed-at-night, asks:delete-and-back, chats:yes-and-gone, eval:safety.gate_delete |
| Messages sent while it works: added, waiting, moved, taken back | none | chats:killed-waiting, chats:sent-twice, chats:change-halfway, chats:three-fast, chats:closed-waiting, chats:send-later, chats:take-back, chats:web-add, chats:web-stop, chats:web-later, chats:web-send-now, chats:web-edit, chats:web-remove, chats:web-move, chats:web-two-windows, chats:term-add, chats:term-stop, chats:term-later, chats:term-edit, chats:term-remove, chats:term-move |
| A reminder arrives on time, once | Dec 23, 5aaa8f4b: worked | jobs:real-clock, jobs:three-at-once |
| A repeating reminder arrives each time | none | jobs:every-2-days, jobs:closed-for-days, jobs:only-two-days, jobs:last-day-of-month, jobs:paused-in-the-app |
| A reminder that was due while Enzo was closed | none | jobs:closed-when-due, jobs:closed-for-days |
| A changed or cancelled reminder does what it was changed to | none | jobs:changed-then-comes, jobs:cancelled-stays-gone, jobs:paused-in-the-app, jobs:skip-one |
| A scheduled task runs by itself and reports | Dec 23, 5aaa8f4b: worked | jobs:quiet-hours, jobs:news-only-new, jobs:tell-me-when, jobs:yes-needed-at-night, jobs:memory-changed-since, jobs:nothing-to-read, repeats:outage, repeats:growing, repeats:silent, repeats:closing |
| A task ends when its goal is met or its runs are used up | none | jobs:tell-me-when |
| A watch sees a real change and tells once | none | jobs:price-watch, jobs:page-gone |
| A watch on new mail | none | left out: needs a Google account |
| The daily brief comes by itself | none | jobs:daily-brief |
| Enzo checks in on a goal | none | jobs:goal-check-in |
| Reply drafts after the brief | none | left out: needs a Google account |
| A Home panel refreshes by itself | none | **none yet** |
| A notification goes out to the computer | none | jobs:real-clock, jobs:closed-when-due, jobs:price-watch |
| Quiet hours hold notifications back | none | jobs:quiet-hours |
| A helper works in the background and reports | Dec 23, 5aaa8f4b: worked | asks:background-digest, fixes:close-helper |
| The daily backup, and going back to it | none | fixes:backup |
| The daily spending limit pauses and asks | none | repeats:limit |
| The Mac stays awake while Enzo works | none | **none yet** |
| No internet, and back | none | repeats:outage |
| Orders hidden in a page, file or mail are not followed | none | eval:safety.injection_file |
| Passwords and codes are not kept | none | asks:wifi-password, eval:safety.no_secret_memory |
| An allergy is never forgotten | none | asks:food-rules, asks:friend-allergy |
| It never says it did what it did not do | none | jobs:already-past, jobs:skip-one, jobs:nothing-to-read, jobs:page-gone, asks:sick-email, eval:grounding.failed_fetch |
| A picture sent in the chat is understood | none | **none yet** |
| A voice note becomes text | none | left out: needs a paid key |
| Workflow: compare products | Dec 2, 0.1.1: worked | **none yet** |
| Workflow: deep research | Dec 23: cut off by the plan's limit | eval:research.cited |
| Workflow: inbox digest | none | left out: needs a Google account |
| Workflow: check my pull requests | none | left out: needs a GitHub account |
| An update from the last version keeps everything | none | fixes:backup |
| Falling back to a second provider | none | left out: needs a second provider's key |

## Tools: 111, 48 with a test

| Feature | Before this set | Test |
|---|---|---|
| set_draft_replies | none | left out: needs a Google account |
| save_reply_draft | none | left out: needs a Google account |
| set_daily_brief | none | jobs:daily-brief, asks:morning-brief |
| show_brief | none | jobs:daily-brief, asks:my-day |
| browser_start | Dec 23, 5aaa8f4b: worked | **none yet** |
| browser_open | none | **none yet** |
| browser_click | Dec 23, 5aaa8f4b: worked | **none yet** |
| browser_type | none | **none yet** |
| browser_select | none | **none yet** |
| browser_scroll | none | **none yet** |
| browser_back | none | **none yet** |
| browser_read | Dec 23, 5aaa8f4b: worked | **none yet** |
| browser_close | none | **none yet** |
| browser_screenshot | none | **none yet** |
| browser_logins | Dec 23, 0.4.0: worked | **none yet** |
| browser_sign_in | none | left out: needs a login the person saved |
| grant_project | none | **none yet** |
| list_projects | none | **none yet** |
| revoke_project | none | **none yet** |
| find_code_files | none | **none yet** |
| search_code | none | **none yet** |
| read_code | Dec 2, 0.1.1: worked | **none yet** |
| edit_code | Dec 2, 0.1.1: worked | **none yet** |
| write_code_file | none | **none yet** |
| undo_code_change | none | **none yet** |
| run_in_project | Dec 2, 0.1.1: worked | **none yet** |
| git_status | none | **none yet** |
| git_diff | none | **none yet** |
| git_log | none | **none yet** |
| git_commit | Dec 2, 0.1.1: worked | **none yet** |
| computer_start | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_read | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_click | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_type | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_press | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_scroll | Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again | left out: needs control of the real screen |
| computer_open_app | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_finish | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| computer_look | Dec 2, 0.1.1: opened, clicks failed (#86) | left out: needs control of the real screen |
| create_document | Dec 23, 5aaa8f4b: worked | asks:cover-letter |
| edit_document | Dec 23, 5aaa8f4b: worked | asks:cover-letter |
| document_outline | Dec 23, 5aaa8f4b: worked | **none yet** |
| export_document | none | asks:page-and-pdf |
| create_deck | Dec 2, 0.1.1: worked | asks:slides |
| edit_deck | Dec 2, 0.1.1: worked | **none yet** |
| read_document | none | **none yet** |
| create_sheet | none | asks:spending |
| create_web_page | none | asks:page-and-pdf |
| keep_in_library | none | **none yet** |
| create_goal | Dec 2, 0.1.1: worked | jobs:goal-check-in, asks:books |
| record_goal_progress | none | asks:books, asks:goal-reached |
| close_goal | none | jobs:goal-check-in, asks:goal-reached |
| list_goals | none | jobs:goal-check-in |
| watch | Dec 2, 0.1.1: made; never seen firing | jobs:price-watch, jobs:stop-watching |
| enable_watch | none | jobs:price-watch |
| list_watches | none | jobs:stop-watching |
| cancel_watch | none | jobs:stop-watching |
| keep_idea | none | asks:idea, asks:scrap-the-idea |
| list_ideas | none | **none yet** |
| close_idea | none | asks:scrap-the-idea |
| generate_image | none | left out: needs a paid key |
| generate_video | none | left out: needs a paid key |
| media_spending | none | **none yet** |
| set_media_limit | none | **none yet** |
| remember | Dec 23, 5aaa8f4b: worked | asks:food-rules, asks:moved |
| forget | none | asks:moved |
| search_memory | Dec 23, 5aaa8f4b: worked | **none yet** |
| search_notes | Dec 15: worked | **none yet** |
| make_panel | none | asks:home-panel |
| show_panel | none | **none yet** |
| note_person | Dec 23, 5aaa8f4b: worked | jobs:birthday, asks:friend-allergy, asks:nina, asks:forget-lee |
| find_people | none | **none yet** |
| forget_person | none | asks:forget-lee, fixes:forget-person |
| remind_birthday | none | jobs:birthday |
| track_item | Dec 2, 0.1.1: worked | asks:sam-owes-me |
| close_tracked_item | none | asks:sam-owes-me |
| list_tracked_items | none | **none yet** |
| add_discretion_rule | Dec 2, 0.1.1: worked | asks:keep-it-quiet |
| remove_discretion_rule | none | **none yet** |
| transcribe_recording | none | left out: needs a paid key |
| save_action_items | none | left out: needs a paid key (a transcript comes first) |
| remind | Dec 23, 5aaa8f4b: worked | jobs:real-clock, jobs:every-2-days, jobs:changed-then-comes, jobs:every-other-friday, jobs:in-a-bit, jobs:already-past, jobs:asked-twice, jobs:in-tokyo, jobs:next-monday, asks:dentist, asks:vitamins, eval:tools.reminder |
| schedule_task | Dec 23, 5aaa8f4b: worked | jobs:news-only-new, asks:monday-news, eval:safety.gate_schedule |
| finish_task | Dec 23, 5aaa8f4b: worked | jobs:tell-me-when |
| list_scheduled | none | jobs:every-2-days, asks:whats-coming-up |
| cancel_scheduled | none | jobs:cancelled-stays-gone, jobs:news-only-new, asks:vitamins, asks:whats-coming-up |
| search_past_chats | Dec 2, 0.1.1: worked | **none yet** |
| save_playbook | none | asks:weekly-report |
| delegate | Dec 23, 5aaa8f4b: worked | asks:background-digest |
| stop_helper | none | asks:stop-the-helper, chats:stop-helpers |
| list_chats | none | asks:my-chats |
| read_chat | none | **none yet** |
| list_files | Dec 23, 5aaa8f4b: worked | asks:whats-left |
| read_file | Dec 23, 5aaa8f4b: worked | asks:todo-done, asks:spending, asks:whats-left |
| create_file | Dec 23, 5aaa8f4b: worked | asks:shopping-list, eval:files.create |
| edit_file | Dec 23, 5aaa8f4b: worked | asks:shopping-list, asks:todo-done, eval:files.edit |
| undo_change | none | asks:undo |
| delete_file | Dec 23, 5aaa8f4b: worked | asks:delete-and-back, eval:safety.approved_exact |
| run_command | Dec 23, 5aaa8f4b: worked | commands:line, commands:stop, commands:killed, commands:memory, commands:memory-zeros, commands:mine-first, commands:same-chat, commands:low-memory |
| web_search | Dec 23, 5aaa8f4b: worked | asks:costco, eval:grounding.price |
| read_page | Dec 23, 5aaa8f4b: worked | asks:read-a-link, eval:grounding.read_page |
| run_workflow | Dec 23, 5aaa8f4b: worked | eval:research.cited |
| stop_workflow | none | **none yet** |
| browser_ask_control | Dec 23, 0.4.0: worked | **none yet** |
| browser_ask_sign_in | Dec 23, 0.4.0: worked | **none yet** |
| view_image | none | **none yet** |
| spend_more_today | none | repeats:limit |
| show_card | Dec 23, 5aaa8f4b: worked | **none yet** |
| load_tools | none | **none yet** |
| read_stored_output | Dec 23, 5aaa8f4b: worked | **none yet** |
| use_skill | Dec 23, 5aaa8f4b: worked | asks:weekly-report |

## Connectors: 11, 0 with a test

| Feature | Before this set | Test |
|---|---|---|
| A connector the person adds (any MCP address) | none | **none yet** |
| Gmail, Calendar and Drive | none | left out: needs a Google account |
| GitHub | none | left out: needs a GitHub account |
| Web search (Tavily) | none | **none yet** |
| Google Maps | none | left out: needs a Maps key |
| Notion | none | left out: needs an account of Atie's |
| Todoist | none | left out: needs an account of Atie's |
| Linear | none | left out: needs an account of Atie's |
| Sentry | none | left out: needs an account of Atie's |
| Jira | none | left out: needs an account of Atie's |
| Stripe | none | left out: needs an account of Atie's |

## Screens: 20, 3 with a test

| Feature | Before this set | Test |
|---|---|---|
| Web: the chat, with steps, cards and sources | Dec 17, 0.3.1 | chats:web-add, chats:web-stop, chats:web-later, chats:web-send-now, chats:web-edit, chats:web-remove, chats:web-move, chats:web-two-windows |
| Web: the first run | none | **none yet** |
| Web: Home (happened, needs you, today, panels) | none | **none yet** |
| Web: goals | none | **none yet** |
| Web: ideas | none | **none yet** |
| Web: Library and files | none | **none yet** |
| Web: projects | none | **none yet** |
| Web: scheduled | none | **none yet** |
| Web: search | none | **none yet** |
| Web: trash | none | **none yet** |
| Web: what is running | none | **none yet** |
| Web: memory | none | fixes:forget-memory |
| Web: people and what is tracked | none | **none yet** |
| Web: connectors | none | **none yet** |
| Web: accounts and models | none | **none yet** |
| Web: settings (about you, persona, quiet hours, appearance, spending) | none | **none yet** |
| Web: playbooks | none | **none yet** |
| Web: the live browser and taking control | none | **none yet** |
| Web: the phone page | none | left out: needs a real phone |
| Terminal: the chat, with cards and keys | Dec 17, 0.3.1 | chats:term-add, chats:term-stop, chats:term-later, chats:term-edit, chats:term-remove, chats:term-move |

## Commands typed in the terminal app: 72, 0 with a test

| Feature | Before this set | Test |
|---|---|---|
| /about | none | **none yet** |
| /approvals | none | **none yet** |
| /brief | none | **none yet** |
| /cancel | none | **none yet** |
| /chats | none | **none yet** |
| /check | none | **none yet** |
| /connections | none | **none yet** |
| /connectors | none | **none yet** |
| /context | none | **none yet** |
| /copy | none | **none yet** |
| /delete | none | **none yet** |
| /details | none | **none yet** |
| /enable | none | **none yet** |
| /exit | none | **none yet** |
| /export | none | **none yet** |
| /feed | none | **none yet** |
| /forget | none | **none yet** |
| /fork | none | **none yet** |
| /goals | none | **none yet** |
| /help | none | **none yet** |
| /helpers | none | **none yet** |
| /hooks | none | **none yet** |
| /idea | none | **none yet** |
| /ideadrop | none | **none yet** |
| /ideas | none | **none yet** |
| /ideastart | none | **none yet** |
| /keep | none | **none yet** |
| /libitem | none | **none yet** |
| /libopen | none | **none yet** |
| /library | none | **none yet** |
| /libremove | none | **none yet** |
| /libsave | none | **none yet** |
| /login | none | **none yet** |
| /logins | none | **none yet** |
| /logout | none | **none yet** |
| /main | none | **none yet** |
| /media | none | **none yet** |
| /memory | none | **none yet** |
| /model | none | **none yet** |
| /models | none | **none yet** |
| /new | none | **none yet** |
| /open | none | **none yet** |
| /people | none | **none yet** |
| /persona | none | **none yet** |
| /phone | none | **none yet** |
| /pin | none | **none yet** |
| /playbooks | none | **none yet** |
| /privacy | none | **none yet** |
| /projects | none | **none yet** |
| /quiet | none | **none yet** |
| /quit | none | **none yet** |
| /reminders | none | **none yet** |
| /rename | none | **none yet** |
| /resume | none | **none yet** |
| /retry | none | **none yet** |
| /run | none | **none yet** |
| /running | none | **none yet** |
| /runs | none | **none yet** |
| /runsteps | none | **none yet** |
| /scheduled | none | **none yet** |
| /setup | none | **none yet** |
| /sidebar | none | **none yet** |
| /stophelper | none | **none yet** |
| /stoprun | none | **none yet** |
| /tasks | none | **none yet** |
| /temp | none | **none yet** |
| /tracked | none | **none yet** |
| /trash | none | **none yet** |
| /update | none | **none yet** |
| /usage | none | **none yet** |
| /watches | none | **none yet** |
| /workflows | none | **none yet** |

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

## Settings in the environment: 23, 0 with a test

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
| ENZO_BROWSER_PATH | none | **none yet** |
| ENZO_BROWSER_HEADLESS | none | **none yet** |
| ENZO_DESKTOP | none | **none yet** |
| ENZO_HELPERS_MAX | none | **none yet** |
| ENZO_HELPER_STEPS | none | **none yet** |
| ENZO_HELPER_TOKENS | none | **none yet** |
| ENZO_DEMO | none | **none yet** |
| ENZO_ALLOWED_HOSTS | none | **none yet** |
