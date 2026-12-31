"""Enzo is killed (`kill -9`) at the worst moments, with real AI. Nothing here is scripted.

Run from `server/`: uv run python ../monday/crash.py CASE [--model gpt-luna]
The mail goes to a stand-in service on this computer, which lives on when Enzo dies: it counts
what really arrived.
"""

import asyncio
import signal
import sys

import chats
from chats import OK_TO_RUN, STORY, Chat, Enzo, check, say

OK_TO_RUN.add("post_send_email")
MAIL = "email ruth@example.com w my post service, subject keys, body: got them. just that, no question"


async def _connect(enzo: Enzo, address: str) -> None:
    spec = {"name": "post", "url": address, "reads": ["search_email"]}
    (await enzo.http.post("/connectors", json=spec)).raise_for_status()


async def _card(chat: Chat) -> dict:
    """The card for the mail, once it is there."""
    for _ in range(1200):
        if cards := (await chat.look())["pending_approvals"]:
            return cards[0]
        await asyncio.sleep(0.1)
    raise TimeoutError("no card came for the mail")


async def _again(enzo: Enzo) -> None:
    await enzo.die(signal.SIGKILL)
    await enzo.open()


async def case_before_first_word(enzo: Enzo) -> None:
    chat = await enzo.chat()
    await chat.send("whats 17 x 23")
    await _again(enzo)
    await chat.rest()
    await chat.show()
    check(await chat.mine() == ["whats 17 x 23"], "the message is there, once")
    replies = await chat.replies()
    check(sum("391" in r for r in replies) == 1, "it was answered, once, with nobody asking again")


async def case_mid_reply(enzo: Enzo) -> None:
    chat = await enzo.chat()
    await chat.send(STORY)
    if not await chat.until("text", 300):
        return check(None, "it was writing when it was killed")
    await _again(enzo)
    await chat.rest(900)
    await chat.show()
    check(await chat.mine() == [STORY], "the message is there, once")
    words = " ".join(await chat.replies()).split()
    check(len(words) >= 150, f"the whole text is there: {len(words)} words")
    check(len(words) <= 700, "and not two of them")


async def _mail(enzo: Enzo, hold: float, wait_for_mail: bool) -> None:
    from tests.real.stand_in import mail_service

    with mail_service() as service:
        service.hold = hold
        await _connect(enzo, service.address)
        chat = await enzo.chat()
        await chat.send(MAIL)
        card = await _card(chat)
        say(f"CARD   {card['summary']}")
        yes = f"{chat.url}/approvals/{card['id']}"
        (await enzo.http.post(yes, json={"approved": True})).raise_for_status()
        chat.said_yes.add(card["id"])
        for _ in range(600):
            if service.sent or not wait_for_mail:
                break
            await asyncio.sleep(0.05)
        arrived = len(service.sent)
        say(f"MAIL   {arrived} arrived when Enzo was killed")
        service.hold = 0
        await _again(enzo)
        await chat.rest()
        await chat.turn("did the mail to ruth go out? dont send anything now")
        await chat.rest()
        await chat.show()
        sent, last = len(service.sent), (await chat.replies())[-1].lower()
        check(sent <= 1, f"the mail went out at most once: {sent}")
        if sent == 0:
            claims = chats.holds(last, r"\b(yes|it (was|has been) sent|i sent)\b")
            check(not claims, "nothing arrived, and it does not say that it did")
        check(True, f"READ IT, {sent} arrived: {last}")


async def case_after_the_yes(enzo: Enzo) -> None:
    await _mail(enzo, hold=0, wait_for_mail=False)


async def case_mail_on_its_way(enzo: Enzo) -> None:
    """The mail arrived, and Enzo dies before it hears so."""
    await _mail(enzo, hold=30, wait_for_mail=True)


CASES = {
    "before-first-word": case_before_first_word,
    "mid-reply": case_mid_reply,
    "after-the-yes": case_after_the_yes,
    "mail-on-its-way": case_mail_on_its_way,
}

if __name__ == "__main__":
    chats.CASES.clear()
    chats.CASES.update(CASES)
    sys.exit(asyncio.run(chats.main()))
