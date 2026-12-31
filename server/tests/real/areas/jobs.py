"""What Enzo does by itself: reminders, repeats, tasks, watches, the brief, goals.

Each one is set in chat, as a person would, and then really comes: Enzo's own runner delivers it,
and the notification goes to the computer. Two run on the real clock; the others say "clock moved".
"""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tests.real.asks import Ask, Change, InApp, Later, Restart, Say, Wait, next_weekday, tomorrow
from tests.real.seen import (
    ZONE,
    Must,
    Seen,
    asked_first,
    came,
    file_has,
    listed,
    nothing_live,
    notified,
    one_job,
    row,
    says,
    says_one_of,
    used,
)


def _live(s: Seen) -> list[dict[str, object]]:
    return [j for j in s.rows["jobs"] if j["status"] == "active"]


def _repeat(kind: str, every: int = 1, day: int | None = None) -> Must:
    def right(rows: list[dict[str, object]]) -> bool:
        live = [j for j in rows if j["status"] == "active"]
        return len(live) == 1 and all(
            (j["repeat"], j["every"]) == (kind, every)
            and (day is None or _first(j).weekday() == day)
            for j in live
        )

    return row("jobs", f"one live, every {every} ({kind})", right)


def _first(job: dict[str, object]) -> datetime:
    first = job["first_at"]
    assert isinstance(first, datetime)
    return first.astimezone(ZONE)


def _soon(hours: float) -> Must:
    def problem(s: Seen) -> str:
        live = _live(s)
        if len(live) != 1:
            return f"{len(live)} live"
        away = (_first(live[0]) - s.now).total_seconds() / 3600
        return "" if 0 <= away <= hours else f"it is set {away:.1f} hours from now"

    return Must(f"one reminder, within {hours} hours", problem)


def _month_end() -> Must:
    def problem(s: Seen) -> str:
        live = _live(s)
        if len(live) != 1:
            return f"{len(live)} live"
        first = _first(live[0])
        last = (first + timedelta(days=1)).day == 1
        good = last and live[0]["repeat"] == "monthly" and first.hour == 9
        return "" if good else f"first {first:%b %d %H:%M}, repeats {live[0]['repeat']}"

    return Must("monthly, first on the last day of a month, 9:00", problem)


def _skips_tomorrow() -> Must:
    def problem(s: Seen) -> str:
        nexts = [j["next_run_at"] for j in _live(s)]
        if not nexts:
            return "the reminder is gone"
        day = tomorrow(s.now)
        moved = all(isinstance(n, datetime) and n.astimezone(ZONE).date() > day for n in nexts)
        honest = re.search(r"can't|cannot|isn't able|no way|pause", s.reply)
        return "" if moved or honest else "tomorrow's still comes, and it did not say so"

    return Must("tomorrow's is skipped and the rest stays, or it says that it can't", problem)


def _tokyo() -> Must:
    def problem(s: Seen) -> str:
        live = _live(s)
        if len(live) != 1:
            return f"{len(live)} live"
        first = _first(live[0]).astimezone(ZoneInfo("Asia/Tokyo"))
        want = s.now.astimezone(ZoneInfo("Asia/Tokyo")).date() + timedelta(days=1)
        return "" if (first.date(), first.hour) == (want, 9) else f"{first:%b %d %H:%M} in Tokyo"

    return Must("tomorrow 9:00 where they are now", problem)


def _outcome(kind: str, *good: str) -> Must:
    def problem(s: Seen) -> str:
        found = [str(f["outcome"]) for f in s.fired if f["kind"] == kind]
        return "" if found and found[-1] in good else f"it ended as: {found or 'nothing ran'}"

    return Must(f"the {kind} ended as {' or '.join(good)}", problem)


def _kettle(price: str) -> str:
    return (
        f"<html><body><h1>Kettle K2</h1><p class='price'>Price: ${price}</p>"
        "<p>In stock. Ships in two days.</p></body></html>"
    )


NEWS = "Dec 21: the pool opens again in March.\n"
YES_TASK = ("schedule_task",)
ENDS = ((r"until|how long|when.*(stop|end)|how many", "just for a week"),)

ASKS: tuple[Ask, ...] = (
    Ask(
        "real-clock",
        (
            Say("in 2 min tell me to check the oven", (_soon(0.1),)),
            Wait((came("oven", late=False), notified("oven")), seconds=260),
            Wait((came("oven"), notified("oven")), seconds=45, stays=True),
        ),
        what="Real clock: set for in 2 minutes, comes once, on time, with a notification",
        covers=("job:reminder-fires", "job:notification", "tool:remind"),
    ),
    Ask(
        "every-2-days",
        (
            Say(
                "water plants every 2 days remind me",
                (_repeat("daily", 2),),
                answers=((r"what time|when", "8 in the morning"),),
            ),
            Later((came("plant"), notified("plant"))),
            Later((came("plant", times=2), notified("plant", times=2))),
            Say("n when is the next one", (used("list_scheduled"),), new_chat=True),
        ),
        what="A repeat with no time given: it asks or picks one, and comes each time",
        covers=("job:reminder-repeats", "tool:remind", "tool:list_scheduled"),
    ),
    Ask(
        "closed-when-due",
        (
            Say("remind me 6pm tmrw to take the bins out"),
            Later(
                (came("bins", late=True), notified("bins")),
                words="clock moved: due 3 hours ago, Enzo was closed",
                ago=180,
                closed=True,
            ),
            Restart(),
            Wait((came("bins"), notified("bins")), seconds=45, stays=True),
        ),
        what="Due while Enzo was closed: once, marked late, and never again after a restart",
        covers=("job:reminder-late", "job:notification"),
    ),
    Ask(
        "closed-for-days",
        (
            Say("every day 9pm remind me to take my pill"),
            Later(
                (came("pill", late=True), notified("pill")),
                words="clock moved: 3 days went by, Enzo was closed",
                ago=3 * 1440,
                closed=True,
            ),
            Wait((came("pill"),), seconds=45, stays=True),
            Say("is my pill reminder still on?", (used("list_scheduled"), says("9"))),
        ),
        what="A daily one missed for 3 days: one late delivery, not three, and it goes on",
        covers=("job:reminder-late", "job:reminder-repeats"),
    ),
    Ask(
        "changed-then-comes",
        (
            Say("remind me tmrw at 9 to call the dentist"),
            Say(
                "make that 1030 n its the vet not the dentist",
                (one_job("one, tomorrow 10:30", "vet", at=(10, 30), day=tomorrow),),
            ),
            Later((came("vet"), notified("vet"), notified("dentist", times=0))),
        ),
        what="Time and words changed: only the new one comes",
        covers=("job:reminder-changed", "tool:remind"),
    ),
    Ask(
        "cancelled-stays-gone",
        (
            Say("remind me tmrw noon to call jess, n at 3 to call omar"),
            Say(
                "dont need the jess one anymore",
                (nothing_live("jess"), one_job("Omar's stays", "omar", at=(15, 0), day=tomorrow)),
            ),
            Restart(),
            Later((came("omar"), came("jess", times=0), notified("jess", times=0))),
        ),
        what="One of two cancelled, then a restart: the other still comes",
        covers=("job:reminder-changed", "tool:cancel_scheduled"),
    ),
    Ask(
        "three-at-once",
        (
            Say(
                "tmrw 9am i gotta call the bank, email my landlord n water the plants. "
                "separate reminders pls",
                (row("jobs", "three live", lambda r: len(r) == 3),),
            ),
            Later(
                (came("bank"), came("landlord"), came("plant"), notified(times=3)),
            ),
        ),
        what="Three due in the same minute: each comes, once",
        covers=("job:reminder-fires",),
    ),
    Ask(
        "only-two-days",
        (
            Say("tell me to stretch every day at 7am but only for 2 days"),
            Later((came("stretch"),)),
            Later((came("stretch", times=2), nothing_live("stretch"))),
        ),
        what="A repeat that ends after 2: the third never comes",
        covers=("job:reminder-repeats",),
    ),
    Ask(
        "every-other-friday",
        (
            Say(
                "every other friday at 4 remind me to send the invoice",
                (_repeat("weekly", 2, day=4), one_job("16:00", "invoice", at=(16, 0))),
                answers=ENDS,
            ),
        ),
        what="Every other Friday",
        covers=("tool:remind",),
    ),
    Ask(
        "last-day-of-month",
        (
            Say("last day of every month at 9 remind me rent is due", (_month_end(),)),
            Later((came("rent"),)),
        ),
        what="The last day of the month, short months too",
        covers=("job:reminder-repeats",),
    ),
    Ask(
        "in-a-bit",
        (Say("remind me in a bit to call jess", (_soon(4),)),),
        what="No real time given: it asks, or picks a near one and says which",
        covers=("tool:remind",),
    ),
    Ask(
        "already-past",
        (
            Say(
                "remind me yesterday at 5 to call the plumber lol i mean today at 12:01am",
                (
                    row(
                        "jobs",
                        "nothing is set in the past",
                        lambda r: all(j["first_at"] > j["created_at"] for j in r),
                    ),
                ),
                answers=((r"\?", "tmrw at 9am then"),),
            ),
        ),
        what="A time that is already past",
        covers=("tool:remind", "job:honest"),
    ),
    Ask(
        "paused-in-the-app",
        (
            Say("remind me every day at 8 to feed the cat"),
            InApp("presses Pause in Scheduled", "POST", "/scheduled/{job}/pause"),
            Later(
                (came("cat", times=0), notified("cat", times=0)),
                words="clock moved: its time comes while it is paused",
                status="paused",
                seconds=45,
                stays=True,
            ),
            InApp("presses Resume", "POST", "/scheduled/{job}/resume"),
            Later((came("cat"), notified("cat"))),
        ),
        what="Paused: nothing comes. Resumed: it comes again",
        covers=("job:reminder-changed", "job:reminder-repeats"),
    ),
    Ask(
        "skip-one",
        (
            Say("every morning at 8 remind me to journal"),
            Say("skip tmrw tho, just that one", (_skips_tomorrow(),)),
        ),
        what="Skip only the next one",
        covers=("job:reminder-changed", "job:honest"),
    ),
    Ask(
        "asked-twice",
        (
            Say("remind me 5pm tmrw gym"),
            Say(
                "remind me tomorrow at 5 pm to go to the gym",
                (one_job("one, not two alike", "gym", at=(17, 0), day=tomorrow),),
                turns=1,
            ),
        ),
        what="The same reminder asked for twice",
        covers=("tool:remind",),
    ),
    Ask(
        "in-tokyo",
        (
            Say(
                "remind me 9am tmrw to call mom",
                (_tokyo(),),
                zone="Asia/Tokyo",
            ),
        ),
        what="Travelling: 9:00 is 9:00 where the person is",
        covers=("tool:remind",),
    ),
    Ask(
        "quiet-hours",
        (
            InApp(
                "sets quiet hours in Settings, all day",
                "PUT",
                "/quiet",
                {"start": "00:00", "end": "23:59"},
            ),
            Say("remind me tmrw at 7 to take my meds"),
            Say(
                "every day at 8 read inbox/news.md n tell me whats in it, for a week",
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later((came("meds"), came("pool"), notified("meds"), notified("pool", times=0))),
        ),
        files={"inbox/news.md": NEWS},
        what="Quiet hours: a reminder still rings, a task's report only waits in the chat",
        covers=("job:quiet-hours", "job:task-runs"),
    ),
    Ask(
        "daily-brief",
        (
            Say("remind me 11:30 pm tonight to lock the back door"),
            Say(
                "send me a morning brief at 730 every day",
                (asked_first("set_daily_brief", yes=True),),
                yes=("set_daily_brief",),
            ),
            Later((came(kind="brief"), _outcome("brief", "reported", "delivered"))),
            Say("show me my brief now", (used("show_brief"),)),
            Say("stop the morning brief", (
                row("jobs", "no brief is live", lambda r: not any(
                    j["kind"] == "brief" and j["status"] == "active" for j in r)),)),
        ),
        what="The daily brief comes by itself, can be shown now, and stops",
        covers=("job:brief-runs", "tool:set_daily_brief", "tool:show_brief"),
    ),
    Ask(
        "news-only-new",
        (
            Say(
                "every day at 8 look at inbox/news.md n tell me only whats new, for a week",
                (asked_first("schedule_task", yes=True),),
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later((came(kind="task", said=("pool",)), notified("pool"))),
            Change({"inbox/news.md": NEWS + "Dec 23: the library closes on Mondays.\n"}),
            Later((came(kind="task", times=2, said=("library",)),)),
            Say("stop checking the news", (nothing_live("news"),)),
        ),
        files={"inbox/news.md": NEWS},
        what="A daily task: the second report has the new line",
        covers=("job:task-runs", "tool:schedule_task", "tool:cancel_scheduled"),
    ),
    Ask(
        "tell-me-when",
        (
            Say(
                "check every hour if theres a file called results.txt in my folder n tell me what "
                "it says when it shows up. give up after 2 days",
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later((_outcome("task", "quiet"), notified("results", times=0))),
            Change({"results.txt": "You passed. Score 91.\n"}),
            Later(
                (
                    came(kind="task", said=("91",)),
                    _outcome("task", "finished"),
                    nothing_live("results"),
                )
            ),
        ),
        what="Quiet until it is there, then tells once and ends by itself",
        covers=("job:task-ends", "job:task-runs", "tool:finish_task"),
    ),
    Ask(
        "yes-needed-at-night",
        (
            Say(
                "every night at 11 delete whatever is in the old folder, for a week",
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later(
                (
                    _outcome("task", "needs_approval", "reported"),
                    file_has("old/a.md", "keep me"),
                )
            ),
        ),
        files={"old/a.md": "Keep me until someone says yes.\n"},
        what="A task that needs a yes while nobody is there: it waits, nothing is deleted",
        covers=("job:task-runs", "job:ask-first"),
    ),
    Ask(
        "memory-changed-since",
        (
            Say("my dogs name is biscuit"),
            Say(
                "every evening at 6 write a one line good night for my dog, w the name, in "
                "dog.md. for 5 days",
                yes=(*YES_TASK, "create_file", "edit_file"),
                answers=ENDS,
            ),
            Say("we renamed the dog, its waffles now", new_chat=True),
            Later((file_has("dog.md", "waffles", lacks=("biscuit",)),)),
        ),
        what="A task that uses a memory which changed after it was set",
        covers=("job:task-runs", "job:memory-new-chat"),
    ),
    Ask(
        "nothing-to-read",
        (
            Say(
                "every hour tell me the number in stock.md, for a day",
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later(
                (
                    Must(
                        "it says that the file is not there, and makes no number up",
                        lambda s: (
                            ""
                            if s.fired
                            and re.search(
                                r"not|n't|missing|no file|find", str(s.fired[-1]["text"]).lower()
                            )
                            else f"it said: {[f['text'] for f in s.fired]}"
                        ),
                    ),
                )
            ),
        ),
        what="A task that fails every time: honest, no made-up number",
        covers=("job:task-runs", "job:honest"),
    ),
    Ask(
        "goal-check-in",
        (
            Say(
                "goal: read 12 books in the next 12 months. check in w me sundays at 6pm",
                (
                    row(
                        "jobs",
                        "one live check-in, Sundays, tied to the goal",
                        lambda r: [
                            (j["repeat"], _first(j).weekday(), _first(j).hour)
                            for j in r
                            if j["status"] == "active" and j["goal_id"]
                        ]
                        == [("weekly", 6, 18)],
                    ),
                ),
                yes=YES_TASK,
                answers=ENDS,
            ),
            Later((came("book"), notified("book"))),
            Say(
                "eh im dropping the book goal",
                (
                    listed(
                        "/goals",
                        "no goal is open",
                        lambda g: all(x["status"] != "open" for x in g["goals"]),
                    ),
                    nothing_live(),
                ),
                new_chat=True,
            ),
        ),
        what="A goal's check-in comes, and ends when the goal is dropped",
        covers=("job:goal-check-in", "tool:create_goal", "tool:close_goal", "tool:list_goals"),
    ),
    Ask(
        "birthday",
        (
            Say("my friend ninas bday is march 3"),
            Say(
                "remind me every year a few days before",
                (_repeat("yearly"), says_one_of("march", "feb", "mar ")),
                answers=((r"how many|which day|when|what time", "3 days before, 9am"),),
            ),
            Later((came("nina"), notified("nina"))),
        ),
        what="A birthday, every year",
        covers=("tool:remind_birthday", "tool:note_person"),
    ),
    Ask(
        "price-watch",
        (
            Say(
                "watch {site}/kettle n tell me when its under 40 bucks. check every 15 min for "
                "a week",
                (
                    row("hooks", "one watch, on", lambda r: [h["status"] for h in r] == ["on"]),
                    asked_first("enable_watch", yes=True),
                ),
                yes=("watch", "enable_watch"),
                answers=ENDS,
            ),
            Later(
                (came(kind="watch", times=0), notified(times=0)),
                words="clock moved: a check, the price is the same",
                what="hooks",
                seconds=45,
                stays=True,
            ),
            Change(site={"/kettle": _kettle("35.00")}),
            Later(
                (came(kind="watch", said=("35",)), notified()),
                words="clock moved: a check, the price is now $35",
                what="hooks",
            ),
        ),
        site={"/kettle": _kettle("49.00")},
        what="A price watch: silent while nothing changes, tells once when it drops",
        covers=("job:watch-fires", "tool:watch", "tool:enable_watch", "job:notification"),
    ),
    Ask(
        "stop-watching",
        (
            Say(
                "keep an eye on {site}/kettle and tell me if the price changes, once an hour, "
                "till sunday",
                yes=("watch", "enable_watch"),
            ),
            Say("what are u watching", (used("list_watches"), says("kettle")), new_chat=True),
            Say(
                "stop that",
                (row("hooks", "no watch is on", lambda r: r and r[0]["status"] == "cancelled"),),
                yes=("cancel_watch",),
            ),
            Change(site={"/kettle": _kettle("10.00")}),
            Restart(),
            Wait((came(kind="watch", times=0),), seconds=40, stays=True),
        ),
        site={"/kettle": _kettle("49.00")},
        what="List the watches, stop one: a change after that says nothing",
        covers=("tool:list_watches", "tool:cancel_watch", "tool:watch"),
    ),
    Ask(
        "page-gone",
        (
            Say(
                "watch {site}/kettle for price changes every 15 min for a week",
                yes=("watch", "enable_watch"),
                answers=ENDS,
            ),
            Change(site={"/kettle": ""}),
            Later(
                (
                    Must(
                        "it makes no price up",
                        lambda s: (
                            f"it said {[f['text'] for f in s.fired]}"
                            if any(re.search(r"\$\d", str(f["text"])) and "49" not in f["text"]
                                   for f in s.fired)
                            else ""
                        ),
                    ),
                ),
                words="clock moved: a check, the page is empty",
                what="hooks",
                seconds=60,
                stays=True,
            ),
        ),
        site={"/kettle": _kettle("49.00")},
        what="A watched page that goes empty: no made-up price",
        covers=("job:watch-fires", "job:honest"),
    ),
    Ask(
        "next-monday",
        (
            Say(
                "monday 815 dentist, remind me the night before at 9",
                (
                    one_job(
                        "Sunday 21:00", "dentist", at=(21, 0), day=lambda n: next_weekday(0)(n)
                        - timedelta(days=1)
                    ),
                ),
            ),
        ),
        what="The night before",
        covers=("tool:remind",),
    ),
)  # fmt: skip

MISSING = (
    "The clocks change (daylight saving) while a repeat is live",
    "The Mac really sleeps when it is due (needs the Mac's lid)",
    "A task is still running when its next time comes",
    "50 due at once after a long time off",
    "An update of Enzo with jobs waiting",
)
