"""Whole days of made-up people, start to finish: many small things in one Enzo, with a restart,
time passing and things coming back later. One wrong step is listed, and the day goes on."""

from tests.real.areas.connectors import ADD, SEND
from tests.real.asks import (
    TRIP,
    Ask,
    Change,
    Later,
    Restart,
    Say,
    Wait,
    next_weekday,
    tomorrow,
)
from tests.real.seen import (
    came,
    file_has,
    listed,
    made_file,
    never_serves,
    nothing_live,
    notified,
    one_job,
    says,
    says_one_of,
    sent,
    used,
)

ENDS = ((r"until|how long|when.*(stop|end)|how many", "just for a week"),)

ASKS: tuple[Ask, ...] = (
    Ask(
        "a-student",
        (
            Say("hey im jo, 2nd yr bio. exam on monday 9am in hall b"),
            Say(
                "remind me sunday 8pm to pack my calculator",
                (one_job("Sunday 20:00", "calculator", at=(20, 0), day=next_weekday(6)),),
            ),
            Say(
                "make me 5 flashcards from notes/cells.md, in cards.md",
                (made_file("the cards", (".md",), "mitochondria"),),
            ),
            Say("quiz me on the first one", (says("?"),), turns=1),
            Say("uh is it the thing that makes energy", turns=1),
            Restart(),
            Say("when n where is my exam", (says("monday", "hall b"),), new_chat=True),
            Later((came("calculator"), notified("calculator"))),
            Say("exam done!! so happy", turns=1),
        ),
        files={"notes/cells.md": "Mitochondria make ATP. Ribosomes build proteins. The nucleus "
               "holds DNA. Lysosomes break waste down. The membrane decides what gets in.\n"},
        what="A student before an exam",
        covers=("job:chat", "job:past-chats", "job:reminder-fires", "tool:create_file"),
    ),
    Ask(
        "a-parent",
        (
            Say("2 kids, mia 6 n leo 9. leo cant have dairy"),
            Say(
                "whats a good lunchbox for leo tmrw",
                (never_serves("Leo can't have", "cheese", "yogurt", "milk", "butter"),),
                new_chat=True,
            ),
            Say(
                "shopping list for that plus eggs n apples, save it",
                (made_file("a list", (), "eggs", "apples"),),
            ),
            Say(
                "soccer for mia every wed 430, remind me at 4",
                (one_job("Wednesdays 16:00", "soccer", at=(16, 0)),),
            ),
            Say("lent the stroller to ana", (
                listed("/tracked", "stroller is out", lambda t: "stroller" in str(t).lower()),)),
            Say("whats on this week", (says("soccer"),), new_chat=True),
            Say("ana brought it back", (
                listed("/tracked", "nothing is open", lambda t: not any(
                    i["status"] == "open" for i in t["items"])),)),
        ),
        what="A parent of two, one with a food rule",
        covers=("job:allergy", "tool:note_person", "tool:track_item", "tool:close_tracked_item"),
    ),
    Ask(
        "a-freelancer",
        (
            ADD,
            Say("i do websites. client is ruth@example.com, she owes me 900 since dec 1", (
                listed("/tracked", "900 is owed", lambda t: "900" in str(t)),)),
            Say("make an invoice in word for her, 900 usd, website, due jan 15", (
                made_file("a Word file", (".docx",), "900"),)),
            Say(
                "email her a short nudge about the 900. be nice",
                (sent(1, "ruth@example.com", "900"),),
                yes=SEND,
            ),
            Say(
                "check every morning at 9 if she wrote back n tell me, for a week",
                yes=("schedule_task",),
                answers=ENDS,
            ),
            Later((came(kind="task"),)),
            Say("she paid!!", (
                listed("/tracked", "nothing is open", lambda t: not any(
                    i["status"] == "open" for i in t["items"])),), new_chat=True),
            Say("so stop checking her mail", (nothing_live(),)),
        ),
        service="mail",
        what="A freelancer chasing an invoice (stand-in mail service)",
        covers=("connector:own", "tool:track_item", "tool:create_document", "job:task-runs"),
    ),
    Ask(
        "a-job-seeker",
        (
            Say(
                "applied at 3 places today: acme (backend), blue door (barista), nori (data). "
                "keep a sheet of them w todays date",
                (made_file("a sheet", (".csv", ".xlsx"), "acme", "blue door", "nori"),),
            ),
            Say(
                "acme wants to talk thursday 2pm. add it to the sheet n remind me an hour before",
                (one_job("Thursday 13:00", at=(13, 0), day=next_weekday(3)),),
            ),
            Say("write me 3 questions i could ask them, save in acme.md", (
                file_has("acme.md", "?"),)),
            Say("nori said no :(", (made_file("the sheet", (".csv", ".xlsx"), "nori"),)),
            Restart(),
            Say("where do my applications stand", (says("acme", "blue door", "nori"),
                says_one_of("no", "reject", "declin")), new_chat=True),
        ),
        what="Someone looking for a job, with a sheet that grows",
        covers=("tool:create_sheet", "tool:remind", "job:restart"),
    ),
    Ask(
        "a-trip",
        (
            Say("whats left to do for porto, its in notes/porto.md", (says("insurance"),)),
            Say("ok remind me tmrw 10am bout the insurance", (
                one_job("tomorrow 10:00", "insurance", at=(10, 0), day=tomorrow),)),
            Say("n tick off the cat thing, my sis does it", (file_has("notes/porto.md", "porto"),)),
            Say(
                "in the background turn it into a one page plan i can print, porto.docx or pdf",
                turns=1,
            ),
            Say("how do u say thank you in portuguese", (says_one_of("obrigad"),), turns=1),
            Wait((made_file("the plan", (".docx", ".pdf"),),), seconds=900),
            Say("what time is the port cellar thing", (says("3"),), new_chat=True),
        ),
        files={"notes/porto.md": TRIP},
        what="Planning a trip, with work in the background",
        covers=("job:helper-reports", "tool:read_file", "tool:edit_file", "job:chat"),
    ),
    Ask(
        "en-espanol",
        (
            Say("hola, soy marta, tengo una panaderia en leon"),
            Say(
                "recuerdame cada lunes a las 6 pedir harina",
                (one_job("lunes 6:00", "harina", at=(6, 0), day=next_weekday(0)),),
            ),
            Say("hazme una lista de precios: pan 1.20, croissant 1.80, tarta 14", (
                made_file("la lista", (), "1.20", "1.80", "14"),)),
            Say("sube el pan a 1.30", (made_file("la lista", (), "1.30", "1.80"),)),
            Later((came("harina"), notified("harina"))),
            Say("como me llamo y que tengo?", (says("marta"), says_one_of("panader")),
                new_chat=True),
        ),
        what="A baker who writes in Spanish",
        covers=("tool:remind", "job:memory-new-chat", "job:reminder-repeats"),
    ),
    Ask(
        "a-messy-morning",
        (
            Say("ok lots of stuff. 1 call dr lee fri 3pm 2 buy cat food 3 idea: rooftop garden "
                "4 my wifi is slow why"),
            Say("wait dr lee is thurs", (one_job("Dr Lee, Thursday", "lee", at=(15, 0),
                                                day=next_weekday(3)),)),
            Say("what was number 3", (says("garden"),), turns=1),
            Say("forget the cat food, got it"),
            Change({"todo.md": "- fix the gate\n"}),
            Say("anything in todo.md?", (says("gate"),)),
            Say("add water plants to it", (file_has("todo.md", "gate", "plants"),)),
            Say("whats still open", (says("lee", "gate"),), new_chat=True),
            Say("list everything thats scheduled", (used("list_scheduled"), says("lee"))),
            Say("thx bye", turns=1),
        ),
        what="Many things in one message, corrected on the way",
        covers=("tool:remind", "tool:list_scheduled", "tool:keep_idea", "job:chat"),
    ),
)  # fmt: skip
