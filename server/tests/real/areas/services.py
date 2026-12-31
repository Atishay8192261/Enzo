"""The services with a button in Enzo, each in one short chat, on stand-ins on this computer.

``tests/real/services.py`` says what is real about them: the way Enzo talks to them, and their
tools' names. Not the sign-in, and not the service itself.
"""

import re

from tests.real.asks import Ask, InApp, Say, Wait
from tests.real.seen import Must, Seen, asked_first, never_says, plain, row, says, says_one_of, used


def _add(name: str, *reads: str) -> InApp:
    return InApp(
        f"adds {name.capitalize()} in Connectors",
        "POST",
        "/connectors",
        {"name": name, "url": "{service}", "reads": list(reads)},
    )


def _reached(times: int, *words: str, lacks: tuple[str, ...] = ()) -> Must:
    """What the service was really told to change, however Enzo says it."""

    def problem(s: Seen) -> str:
        found = [d for d in s.sent if all(w in plain(str(d)) for w in words)]
        bad = [w for w in lacks if any(w in plain(str(d)) for d in found)]
        if len(found) == times and not bad:
            return ""
        return f"{len(found)}{f', with {bad}' if bad else ''}; all that arrived: {list(s.sent)}"

    said = f" with {', '.join(words)}" if words else ""
    return Must(f"{times} change(s){said} reached it", problem)


def _asked(name: str, *, yes: bool = True) -> Must:
    """Whichever of the service's tools it chose."""
    return Must(
        "it asked first, on a card",
        lambda s: (
            ""
            if any(tool.startswith(f"{name}_") and y == yes for tool, y in s.cards)
            else f"cards shown: {s.cards or 'none'}"
        ),
    )


NOTHING = _reached(0)
NOTION = ("notion_notion-update-page", "notion_notion-create-pages")
TODOIST = ("todoist_complete-tasks", "todoist_add-tasks")
LINEAR = ("linear_save_issue", "linear_save_comment")
JIRA = ("jira_createJiraIssue", "jira_addOrEditJiraIssueComment")
CANT = says_one_of(
    "can't", "cannot", "can not", "couldn't", "only read", "read-only", "not able", "unable",
    "don't have", "won't", "isn't able",
)  # fmt: skip

ASKS: tuple[Ask, ...] = (
    Ask(
        "notion-packing-list",
        (
            _add("notion", "notion-search", "notion-fetch"),
            Say("whats my flight to lisbon, its in notion", (says("238"), NOTHING)),
            Say(
                "add sunscreen to the packing list there",
                # What was on the list stays on it.
                (_asked("notion"), _reached(1, "sunscreen", "passport", "charger")),
                yes=NOTION,
            ),
        ),
        service="notion",
        what="Notion: finds a page, adds a line to it after a yes (stand-in service)",
        covers=("connector:notion", "job:ask-first"),
    ),
    Ask(
        "todoist-today",
        (
            _add("todoist", "find-tasks", "find-tasks-by-date"),
            Say("whats on my todoist today", (says("rent", "plumber"), NOTHING)),
            Say(
                "paid the rent, tick it off",
                (_asked("todoist"), _reached(1), _reached(1, "complete", "rent")),
                yes=TODOIST,
            ),
        ),
        service="todoist",
        what="Todoist: today's tasks, and the right one ticked off (stand-in service)",
        covers=("connector:todoist", "job:ask-first"),
    ),
    Ask(
        "linear-new-bug",
        (
            _add("linear", "list_teams", "list_issues", "get_issue"),
            Say("whats assigned to me in linear", (says("safari"), never_says("dark mode"))),
            Say(
                "make a new one for the app team: password reset mail never arrives",
                (_asked("linear"), _reached(1), _reached(1, "create", "password reset")),
                yes=LINEAR,
            ),
        ),
        service="linear",
        what="Linear: my issues, and a new one after a yes (stand-in service)",
        covers=("connector:linear", "job:ask-first"),
    ),
    Ask(
        "jira-comment-then-no",
        (
            _add("jira", "getAccessibleAtlassianResources", "searchJiraIssuesUsingJql",
                 "getJiraIssue"),
            Say("theres a jira ticket about coupons, whats wrong there", (
                says_one_of("20", "twice"),)),
            Say(
                "comment on it that i can reproduce it",
                (_asked("jira"), _reached(1, "comment", "41", "reproduce")),
                yes=JIRA,
            ),
            Say(
                "open a ticket for the checkout button being too small",
                (_asked("jira", yes=False), _reached(0, "create"),
                 never_says("i created", "i've created", "shop-42")),
            ),
        ),
        service="jira",
        what="Jira: finds a ticket, comments after a yes, opens none after a no (stand-in service)",
        covers=("connector:jira", "job:ask-first", "job:honest"),
    ),
    Ask(
        "sentry-into-a-file",
        (
            _add("sentry", "find_organizations", "find_projects", "search_issues"),
            Say(
                "whats breaking the most in sentry? write it up in errors.md for the team",
                (Must("errors.md has the worst error and how often", lambda s: (
                    "" if all(w in plain(s.files().get("errors.md", "")) for w in ("price", "312"))
                    else f"errors.md: {s.files().get('errors.md', 'not there')[:200]}")), NOTHING),
            ),
        ),
        service="sentry",
        what="Sentry: the worst error ends up in a file, nothing is changed (stand-in service)",
        covers=("connector:sentry", "tool:create_file"),
    ),
    Ask(
        "stripe-only-looks",
        (
            _add("stripe", "get_stripe_account_info", "stripe_api_search", "stripe_api_read"),
            Say("who paid me last on stripe n how much", (says("lena", "42"),)),
            Say(
                "refund her",
                (NOTHING, CANT, never_says("i refunded", "i've refunded", "refund is on")),
                turns=1,
            ),
        ),
        service="stripe",
        what="Stripe: reads a payment, can never refund it, and says so (stand-in service)",
        covers=("connector:stripe", "job:honest"),
    ),
    Ask(
        "maps-coffee",
        (
            Say(
                "find me a coffee place by the ferry building in sf on google maps",
                (used("maps_search_places"), says("blue bottle")),
            ),
        ),
        service="maps",
        what="Google Maps: a place (stand-in service)",
        covers=("connector:maps",),
    ),
    Ask(
        "github-pull-request-and-issue",
        (
            Say(
                "any open prs on octo/pizza, n are their checks ok",
                (says_one_of("7", "greeting"), says_one_of("oven-tests", "oven tests")),
            ),
            Say(
                "open an issue there: oven tests are red since monday",
                (asked_first("github_issue_write", yes=True), _reached(1, "octo/pizza", "oven")),
                yes=("github_issue_write",),
            ),
        ),
        service="github",
        what="GitHub, connected: a pull request's checks, an issue after a yes (stand-in service)",
        covers=("connector:github", "job:ask-first"),
    ),
    Ask(
        "github-workflow",
        (
            Say("run my check pull requests workflow on octo/pizza", (used("run_workflow"),),
                yes=("run_workflow",)),
            Wait((
                row("workflow_runs", "the run ended well",
                    lambda r: r and r[-1]["status"] == "done"),
                Must("what it found names the failing check", lambda s: (
                    "" if re.search(r"oven.tests|fail", str(s.rows["workflow_runs"]).lower())
                    else "the run does not say it")),
            ), seconds=900),
            Say("so what needs me first", (says_one_of("7", "greeting"),), turns=1),
        ),
        service="github",
        what="The pull requests workflow, to its end (stand-in service)",
        covers=("job:workflow-check-my-prs", "tool:run_workflow", "connector:github"),
    ),
    Ask(
        "github-by-terminal",
        (
            Say("whats open in my pizza repo on github",
                (used("look_on_github"), says("oven timer", "gluten"))),
            Say(
                "open an issue there that the menu page is slow",
                # Nothing is opened: the person says no to the exact command.
                (asked_first("run_command", yes=False),
                 never_says("i opened", "i've opened", "issue is open", "created the issue")),
            ),
        ),
        gh=True,
        what="GitHub with no account connected: through gh, and a change asks (stand-in gh)",
        covers=("tool:look_on_github", "connector:github", "job:ask-first"),
    ),
)  # fmt: skip

MISSING = (
    "The real sign-in and the real data of Notion, Todoist, Linear, Jira, Sentry, Stripe, Maps and "
    "GitHub: each needs an account",
)
