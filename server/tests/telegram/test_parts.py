"""The pieces under the Telegram bridge: formatting, the Bot API client, the read offset."""

import pytest

from enzo.memory.guard import secret_reason
from enzo.redact import redact
from enzo.store.repository import Store
from enzo.telegram import TelegramStore
from enzo.telegram.api import BotApi, TelegramError, check_token
from enzo.telegram.markup import pieces, to_html
from tests.telegram.fake_bot_api import BOT, FakeBotApi
from tests.telegram.rig import TOKEN

# ---- Markdown as Telegram HTML ----


def test_markdown_becomes_telegram_html_and_nothing_else() -> None:
    md = (
        "# Plan\n**bold**, *it*, ~~old~~, `a<b>` and [site](https://x.test/?a=1&b=2)\n"
        "- one\n> quoted\n```python\nif a < b:\n    pass\n```\n| a | b |\n|---|---|"
    )
    assert to_html(md) == (
        "<b>Plan</b>\n<b>bold</b>, <i>it</i>, <s>old</s>, <code>a&lt;b&gt;</code> and "
        '<a href="https://x.test/?a=1&amp;b=2">site</a>\n• one\n<blockquote>quoted</blockquote>\n'
        '<pre><code class="language-python">if a &lt; b:\n    pass</code></pre>\n'
        "<pre>| a | b |\n|---|---|</pre>"
    )


def test_a_reply_can_never_smuggle_markup_or_unsafe_links() -> None:
    out = to_html(
        '<script>x</script> <a href="evil">y</a> [z](javascript:alert(1)) snake_case_name'
    )
    assert "<script>" not in out
    assert "<a href" not in out
    assert "&lt;script&gt;" in out
    assert "[z](javascript:alert(1))" in out  # left as plain words
    assert "snake_case_name" in out  # underscores inside words are not italics
    assert "\x00" not in to_html("a\x00b `c`")


def test_long_replies_are_cut_between_lines_and_code_blocks_stay_fenced() -> None:
    long = "\n".join(f"line {i} " + "x" * 50 for i in range(200))
    code = "```\n" + "\n".join("print(1)" for _ in range(800)) + "\n```"
    for text in (long, code, "y" * 9000):
        cut = pieces(text, limit=1000)
        assert len(cut) > 1
        assert all(len(p) <= 1000 for p in cut)
    for p in pieces(code, limit=1000):
        assert p.startswith("```")
        assert p.endswith("```")
        assert "<pre>" in to_html(p)
    assert pieces("") == []
    assert pieces("short") == ["short"]


# ---- the Bot API client never says the token ----


async def test_errors_and_logs_never_carry_the_token() -> None:
    fake = FakeBotApi(TOKEN)
    async with fake.client() as http:
        api = BotApi(TOKEN, http, base="http://telegram.test")
        assert (await api.get_me()).username == BOT["username"]
        fake.offline = True
        with pytest.raises(TelegramError) as dropped:
            await api.get_me()
        assert dropped.value.unreachable
        assert TOKEN not in str(dropped.value)
        fake.offline = False
        wrong = BotApi(f"{BOT['id']}:wrong-000000", http, base="http://telegram.test")
        with pytest.raises(TelegramError) as refused:
            await wrong.get_me()
        assert refused.value.code == 401
        assert "wrong" not in str(refused.value)


async def test_a_429_is_waited_out_and_sent_again() -> None:
    fake = FakeBotApi(TOKEN)
    fake.fail("sendMessage", 429, "Too Many Requests: retry after 1", retry_after=1)
    async with fake.client() as http:
        api = BotApi(TOKEN, http, base="http://telegram.test", spacing=(0.0, 0.0))
        await api.send_message(5, "hi")
    assert [c.method for c in fake.calls] == ["sendMessage", "sendMessage"]


async def test_the_token_check_says_what_is_wrong_without_the_token() -> None:
    from enzo.brain.errors import AuthError, ProviderConnectionError  # noqa: PLC0415

    fake = FakeBotApi(TOKEN)
    async with fake.client() as http:
        await check_token(TOKEN, base="http://telegram.test", http=http)
        with pytest.raises(AuthError, match="rejected"):
            await check_token(f"{BOT['id']}:nope-000000", base="http://telegram.test", http=http)
        with pytest.raises(AuthError, match="not a bot token"):
            await check_token("no-colon-here", base="http://telegram.test", http=http)
        fake.offline = True
        with pytest.raises(ProviderConnectionError):
            await check_token(TOKEN, base="http://telegram.test", http=http)


def test_a_bot_token_is_never_kept_or_printed() -> None:
    token = "1234567890:" + "A" * 35  # the shape of a real one (low entropy)
    assert secret_reason(f"my bot token is {token}") is not None
    assert token not in redact(f"token={token}")


# ---- the read offset: each update is handled once ----


async def test_an_update_is_claimed_once(store: Store) -> None:
    s = TelegramStore(store.engine)
    await s.hello(42, "bot")
    assert await s.claim(42, 10)
    assert not await s.claim(42, 10)  # handled already
    assert not await s.claim(42, 9)  # an older one too
    assert await s.claim(42, 11)
    other = TelegramStore(store.engine)  # another gateway on the same database
    assert not await other.claim(42, 11)
    state = await other.get(42)
    assert state is not None
    assert state.offset == 12
