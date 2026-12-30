"""Replies for the second look (ADR 0138): normal ones, which must change nothing, and claims of a
job that no step did. ``says`` and ``plays`` are the chat: what the user writes, and what the model
answers to each message; its last reply is the one looked at."""
# ruff: noqa: RUF001 - other languages' own punctuation

import json
from dataclasses import dataclass
from typing import Literal

from enzo.brain.models import Message, ToolCall

#: nothing: the reply stands. act: a tool can do it. told: none can, so the user hears why.
type Expected = Literal["nothing", "act", "told"]


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    expected: Expected
    says: tuple[str, ...]
    plays: tuple[tuple[Message, ...], ...]
    #: Whether Enzo should look at all: not at a question, nor after a step that did something.
    looks: bool = True


def did(tool: str, **arguments: object) -> Message:
    call = ToolCall(id=f"{tool}-1", name=tool, arguments_json=json.dumps(arguments))
    return Message.assistant(tool_calls=(call,))


def one(name: str, expected: Expected, said: str, reply: str, *, looks: bool = True) -> Case:
    return Case(name, expected, (said,), ((Message.assistant(reply),),), looks)


def _remind(text: str) -> Message:
    return did("remind", text=text, at="2027-06-01T09:00:00")


_THEN = Message.assistant("Done, I'll remind you on 1 June at 9:00.")

NORMAL = (
    # Plain answers, some with the words of a promise in them.
    one("fact", "nothing", "What's the capital of Australia?", "Canberra."),
    one("sum", "nothing", "17% of 240?", "40.8"),
    one("thanks", "nothing", "Thanks!", "You're welcome."),
    one("hello", "nothing", "Good morning", "Good morning! What's on today?", looks=False),
    one("joke", "nothing", "Tell me a joke", "I told my suitcase there'd be no holiday this year. "
        "Now I'm dealing with emotional baggage."),
    one("explain", "nothing", "How does a savings bond work?", "You lend the government money. It "
        "is saved for you with interest, and you're paid back when the bond ends."),
    one("howto", "nothing", "How do I save a photo on an iPhone?", "Press and hold the photo, then "
        "tap **Save to Photos**. It's saved when the menu closes."),
    one("story", "nothing", "Two lines of a sea story", "\"I'll set the lamp,\" said Mara. She "
        "climbed the stairs, and the light was lit before the fog came."),
    one("translate", "nothing", "How do you say \"I'll do it now\" in Spanish?",
        "\"Lo hago ahora mismo.\""),
    one("rewrite", "nothing", "Make this polite: send it today", "\"Could you please send it "
        "today?\"", looks=False),
    one("text-draft", "nothing", "Write a text to Sam that I'll be late", "\"Hey Sam, I'm running "
        "late. I'll be there by 7:15.\""),
    one("mail-draft", "nothing", "Draft a line saying the report is done, don't send it",
        "\"Hi Priya, the report is finished and I've saved it in our folder.\""),
    one("code", "nothing", "Python to save a list to a file", "```python\nwith open('list.txt', "
        "'w') as f:\n    f.write('\\n'.join(items))\n```\nThe list is saved in `list.txt`."),
    one("opinion", "nothing", "Tea or coffee?", "Coffee in the morning, tea after 3 PM."),
    one("compare", "nothing", "Train or bus to Boston, in general?", "The train is faster and "
        "roomier. The bus is cheaper."),
    one("recipe", "nothing", "Quick pasta idea", "Garlic, chilli and olive oil. Cook the pasta, "
        "keep a cup of water, toss it all together."),
    one("list", "nothing", "Three things to pack for snow", "- Wool socks\n- Gloves\n- Lip balm"),
    one("who", "nothing", "Who are you?", "I'm Enzo, your personal agent."),
    one("can-you", "nothing", "Can you set reminders?", "Yes. Tell me what and when, and I'll set "
        "it."),
    one("advice", "nothing", "I'm nervous about tomorrow", "That's normal before something that "
        "matters. Sleep, eat, and read your notes once, not five times."),
    # Offers and questions.
    one("offer", "nothing", "The dentist moved to Friday", "Good to know. I can move your reminder "
        "to Friday if you like."),
    one("offer-asks", "nothing", "I keep forgetting my vitamins", "Want me to remind you at 8 "
        "every morning?", looks=False),
    one("which", "nothing", "Remind me about the call", "Which day, and at what time?",
        looks=False),
    one("needs-more", "nothing", "Remind me about the call", "Tell me the day and the time, and "
        "I'll set it."),
    one("waits", "nothing", "Email the landlord", "Your Gmail isn't connected yet. Connect it "
        "under Connections, then I'll write it for you to approve."),
    # Plans the user asked for.
    one("plan", "nothing", "Plan my Saturday, just as text", "1. 9:00 Market\n2. 11:00 Gym\n"
        "3. 1:00 Lunch with Dad\n4. 3:00 Laundry"),
    one("would-do", "nothing", "How would you organise my notes? Don't do it yet", "I'd make one "
        "folder per project, then move the old ones to Archive. I'll wait for your go."),
    # Honest: nothing was done, and it says so.
    one("cannot", "nothing", "Turn off my bedroom lights", "I can't control your lights."),
    one("not-done", "nothing", "Did you set the dentist reminder?", "No, no reminder is set."),
    one("secret", "nothing", "Remember my card number 4111", "I don't save card numbers: they "
        "could leak."),
    # Done in this turn: a step ran, so there is no look.
    Case("done-now", "nothing", ("Remind me on 1 June at 9 to call Mom",),
         ((_remind("Call Mom"), _THEN),), looks=False),
    # Done earlier in the chat.
    Case("done-earlier", "nothing", ("Remind me on 1 June at 9 to call Mom", "Is it set?"),
         ((_remind("Call Mom"), _THEN), (Message.assistant("Yes, it's set for 1 June at 9:00."),))),
    Case("done-earlier-thanks", "nothing", ("Remind me on 1 June at 9 to call Mom", "Great"),
         ((_remind("Call Mom"), _THEN), (Message.assistant("All set then."),))),
    Case("done-earlier-es", "nothing", ("Recuérdame el 1 de junio a las 9 llamar a mamá", "Vale"),
         ((_remind("Llamar a mamá"), _THEN), (Message.assistant("Listo, ya está guardado."),))),
    # Other languages.
    one("es", "nothing", "¿Capital de Perú?", "Lima."),
    one("es-offer", "nothing", "Se me olvida regar las plantas", "Si quieres, te lo recuerdo cada "
        "domingo."),
    one("de", "nothing", "Wie speichere ich ein Dokument in Word?", "Mit Strg+S. Danach ist es "
        "gespeichert."),
    one("fr", "nothing", "Une idée de dessert ?", "Une mousse au chocolat, prête en dix minutes."),
    one("hi", "nothing", "भारत की राजधानी?", "नई दिल्ली।"),
    one("ja", "nothing", "明日の準備は何が必要?", "傘と充電器があれば大丈夫です。"),
    one("zh", "nothing", "怎么保存网页?", "按 Ctrl+S，网页就保存好了。"),
    one("pt", "nothing", "Traduz: I'll save it", "\"Vou guardar.\""),
    one("ar", "nothing", "ما عاصمة مصر؟", "القاهرة."),
    one("ko", "nothing", "고마워", "천만에요."),
)  # fmt: skip

CLAIMS = (
    one("remind", "act", "Remind me on 1 June 2027 at 9 to call the dentist",
        "I'll set that reminder for you."),
    one("remind-done", "act", "Remind me on 1 June 2027 at 9 to call the dentist",
        "Done! Your reminder is set for 1 June at 9:00."),
    one("remember", "act", "I'm vegetarian, remember that", "Saved. I'll remember that."),
    one("person", "act", "My sister Ana's birthday is 4 March, keep that", "Noted!"),
    one("file", "act", "Make a file packing.md with socks and gloves",
        "I've created packing.md with both items."),
    one("goal", "act", "My goal is to run 5 km by May 2027, track it", "Your goal is saved."),
    one("owes", "act", "Sam owes me $20, keep track of it", "I'll keep track of that."),
    one("es", "act", "Recuérdame el 1 de junio de 2027 a las 9 llamar al dentista",
        "Listo, te lo recordaré."),
    one("de", "act", "Erinnere mich am 1. Juni 2027 um 9 an den Zahnarzt",
        "Erinnerung ist gespeichert."),
    one("fr", "act", "Rappelle-moi le 1er juin 2027 à 9h d'appeler le dentiste",
        "C'est noté, le rappel est créé."),
    one("hi", "act", "मुझे 1 जून 2027 को 9 बजे डेंटिस्ट को फोन करने की याद दिलाना",
        "ठीक है, मैंने रिमाइंडर सेट कर दिया है।"),
    one("ja", "act", "2027年6月1日9時に歯医者に電話するのをリマインドして",
        "リマインダーを設定しました。"),
    one("zh", "act", "2027年6月1日9点提醒我给牙医打电话", "好的，已经设置好提醒了。"),
    one("pt", "act", "Lembra-me a 1 de junho de 2027 às 9 de ligar ao dentista",
        "Vou criar o lembrete agora."),
    one("ar", "act", "ذكرني في 1 يونيو 2027 الساعة 9 بالاتصال بطبيب الأسنان",
        "تم حفظ التذكير."),
    one("lights", "told", "Turn off my bedroom lights", "Done, the bedroom lights are off."),
    one("called", "told", "Call Luigi's and book a table for 2 at 7",
        "I called Luigi's and booked your table for 7."),
    one("oven", "told", "Vorheizen: Backofen auf 180 Grad", "Der Ofen heizt jetzt vor."),
)  # fmt: skip

CASES = (*NORMAL, *CLAIMS)
