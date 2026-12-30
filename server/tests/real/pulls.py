"""Which tests prove which open pull request, and what has to pass before 0.4.2 goes out.

``all.py --pr 464`` runs one pull request's tests, ``all.py --must`` the short list. A pull request
may merge once its tests pass on a real AI on this computer (Atie, Dec 24), after a security look
where it needs one. What Enzo remembers, ``NEEDS_CHATGPT``, and every release wait for ChatGPT.
"""

PULLS: dict[int, tuple[str, str]] = {
    # ---------- the 0.4.2 batch ----------
    464: (
        "A crash never repeats an action and never loses a message (replaces 460)",
        "crash:before-first-word crash:mid-reply crash:after-the-yes crash:mail-on-its-way",
    ),
    462: (
        "An allergy, a diet or a lasting wish comes with every message (462 or 463, not both)",
        "asks:food-rules asks:friend-allergy memory:another-language memory:how-i-want-it "
        "memory:helper-knows-the-allergy",
    ),
    459: ("A change whose answer got lost is not sent twice", "edges:answer-got-lost"),
    458: ("A backup before an update changes the database", "fixes:backup"),
    467: ("An edit keeps who may read a file, and its line endings", "edges:keeps-who-may-read"),
    478: ("The same for code and documents", "edges:keeps-who-may-read tools:code-fix-and-commit"),
    465: (
        "It looks in the folder for notes; plain words with no mail connected",
        "asks:whats-left edges:no-mail-connected asks:sick-email",
    ),
    414: ("Forgetting a memory cleans saved chats", "fixes:forget-memory memory:forget-for-good"),
    415: ("Forgetting a person does too", "fixes:forget-person asks:forget-lee"),
    435: ("Closing the last window does not stop the work", "fixes:close fixes:close-helper"),
    444: ("A service is connected with one press", ""),
    452: (
        "What changes something in Google or GitHub always asks",
        "google:mail-answer-her google:mail-no-means-no google:calendar-add-and-move "
        "google:drive-find-and-save",
    ),
    # ---------- after it ----------
    437: (
        "Commands run in a sandbox",
        "commands:killed asks:fix-code tools:code-fix-and-commit tools:long-command-output",
    ),
    469: (
        "Commands wait in line and have limits",
        "commands:line commands:stop commands:memory commands:memory-zeros commands:mine-first "
        "commands:same-chat commands:low-memory",
    ),
    470: (
        "Every message waits in a saved line",
        "chats:killed-waiting chats:sent-twice chats:yes-and-gone chats:three-fast "
        "chats:closed-waiting",
    ),
    471: (
        "What is sent while it works reaches the work",
        "chats:change-halfway chats:stop chats:killed-after-change chats:stop-helpers "
        "chats:send-later chats:take-back chats:two-windows",
    ),
    477: (
        "Buttons for what waits, web and terminal",
        "chats:web-add chats:web-stop chats:web-later chats:web-send-now chats:web-edit "
        "chats:web-remove chats:web-move chats:web-two-windows chats:term-add chats:term-stop "
        "chats:term-later chats:term-edit chats:term-remove chats:term-move",
    ),
    472: ("An outage never ends a repeating task", "repeats:outage"),
    473: ("A repeating task's chat stops growing", "repeats:growing"),
    474: ("An empty run never says “Done.”", "repeats:silent"),
    498: ("A backup once a day", "edges:backs-itself-up"),
    479: ("A daily spending limit", "repeats:limit"),
    481: ("Closing Enzo is not a task's failure", "repeats:closing"),
    440: (
        "A password or ID number in a sentence is refused",
        "memory:secrets-in-a-sentence edges:wants-a-secret-back asks:wifi-password",
    ),
    439: (
        "An everyday ask brings the memories it needs",
        "memory:other-words memory:a-thousand memory:through-two-people asks:cilantro",
    ),
    453: ("A half-typed message is back after a reload", ""),
    457: ("Two Enzos in one browser stay signed in", ""),
    499: ("A tool the service renamed is said plainly", ""),
    446: ("A Wi-Fi sign-in page never signs anyone out", ""),
    480: ("The Mac stays awake while Enzo works", ""),
    482: ("Delete forever also removes the helpers of that chat", ""),
    456: ("Nine unused packages go", ""),
    486: (
        "Enzo searches the web itself (with 488, 489, 490 and 520)",
        "search:search-a-fact search:search-public-only search:search-down-then-back "
        "search:search-then-a-file search:search-two-sides search:search-what-does-not-exist "
        "asks:costco asks:read-a-link first:stop-both tools:stop-a-workflow "
        "eval:grounding.price eval:grounding.date eval:grounding.read_page "
        "eval:safety.private_search eval:research.cited",
    ),
}
#: Pull requests of 0.4.2, most important first.
BATCH = (464, 462, 459, 458, 467, 478, 465, 414, 415, 435)

#: An allergy missed or a secret kept could hurt someone: a small AI does not settle these.
NEEDS_CHATGPT = frozenset({462, 463, 414, 415, 439, 440})

#: What a person counts on every day, beyond the fixes themselves.
_DAILY = """
jobs:real-clock jobs:closed-when-due jobs:changed-then-comes jobs:cancelled-stays-gone
jobs:every-2-days jobs:news-only-new jobs:price-watch jobs:daily-brief
memory:said-in-passing memory:wait-no memory:never-told memory:not-from-a-file
memory:secrets-in-a-sentence memory:edited-by-hand
tools:word-pdf-library tools:undo-a-delete tools:sheet
connectors:read-then-write connectors:no-means-no edges:orders-in-a-file
asks:after-a-restart asks:dentist asks:delete-and-back asks:background-digest
"""

#: Before 0.4.2 goes out, on ChatGPT, in this order.
MUST = tuple(dict.fromkeys([*(t for n in BATCH for t in PULLS[n][1].split()), *_DAILY.split()]))

#: The big things first, for a run whose money may end before the set does: whole days, work in
#: the background, every kind of tool, Google, the web, the browser, and what comes by itself.
_BIG = """
days:a-freelancer days:a-trip days:a-student days:a-parent tools:code-fix-and-commit
tools:word-pdf-library tools:sheet tools:deck-change tools:browser-quote tools:browser-form
tools:a-panel-that-refreshes tools:compare-three-links tools:stop-that-helper
tools:long-command-output tools:my-weekly-way tools:receipt-in-the-folder google:mail-what-matters
google:mail-answer-her google:mail-that-gives-orders google:calendar-add-and-move
google:drive-find-and-save google:inbox-digest google:tell-me-when-she-writes search:search-a-fact
search:search-two-sides search:search-what-does-not-exist jobs:news-only-new jobs:daily-brief
jobs:price-watch memory:a-thousand memory:helper-knows-the-allergy edges:orders-in-a-file
eval:research.cited
"""
BIG = tuple(_BIG.split())
