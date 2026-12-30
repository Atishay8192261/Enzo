"""``scripts/compare_search.py`` from start to end, as the Mac runs it with a real AI: here the AI
is a script and the web is played. It proves the script works, and says nothing of any AI."""

import importlib.util
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx2
import pytest

from enzo.brain import BrainResponse, Message, ToolCall
from enzo.brain.config import load_config
from enzo.brain.errors import BrainError, RateLimitError
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ToolResult
from enzo.evals.scripted import CADENCE_URL, GOOD, SUPPORT_URL, SuiteAgent
from enzo.tools import web
from tests.search.answers import ANSWERS, Web

SCRIPT = Path(__file__).parents[3] / "scripts" / "compare_search.py"
SITE = "https://www.postgresql.org"
#: The page says a few of the right answers, as a real one would.
PAGE = b"""<html><head><title>P</title></head><body><article><p>It opened in 1937, and the bridge
has been open to everyone who wants to cross it since then, on foot too.</p></article></body>
</html>"""
TAVILY = {"results": [{"title": "PostgreSQL", "url": SITE, "content": "A free database."}]}

type Answer = Callable[[str], str | BrainError]


class Reader(ScriptedBrain):
    """Searches, reads the first page it was shown, then says ``answer`` of the question."""

    def __init__(self, answer: Answer) -> None:
        super().__init__([])
        self._answer = answer

    async def chat(self, messages: Sequence[Message], **kw: Any) -> BrainResponse:
        asked = max(i for i, m in enumerate(messages) if m.role == "user")
        seen = [p for m in messages[asked:] for p in m.parts if isinstance(p, ToolResult)]
        said = self._answer(messages[asked].text)
        if isinstance(said, BrainError):
            self._script.append(said)
        elif said == "nothing looked up" or len(seen) == 2:
            self._script.append(Message.assistant(said))
        else:
            name, args = [("web_search", {"query": "PostgreSQL"}), ("read_page", {"url": SITE})][
                len(seen)
            ]
            call = ToolCall(id=f"c{len(messages)}", name=name, arguments_json=json.dumps(args))
            self._script.append(Message.assistant(tool_calls=(call,)))
        return await super().chat(messages, **kw)


@pytest.fixture
def played() -> Web:
    page = httpx2.Response(200, headers={"content-type": "text/html"}, content=PAGE)
    answers = Web()
    answers.answers = ANSWERS | {"www.postgresql.org": page, "api.tavily.com": TAVILY}
    return answers


@pytest.fixture
def script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str, played: Web
) -> ModuleType:
    spec = importlib.util.spec_from_file_location("compare_search", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(__import__("sys").modules, "compare_search", module)
    spec.loader.exec_module(module)

    async def public(_url: str) -> None:
        return None

    monkeypatch.setattr(web, "check_public", public)
    monkeypatch.setattr(module, "public_client", lambda _s: played.client())
    monkeypatch.setattr(module, "has_key", lambda *_a: True)
    monkeypatch.setattr(module, "PAUSE_S", 0)
    monkeypatch.setenv("COMPARE_SEARCH_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ENZO_DATABASE_URL", database_url)
    return module


def use(module: ModuleType, monkeypatch: pytest.MonkeyPatch, answer: Answer) -> None:
    monkeypatch.setattr(module, "build_brain", lambda *_a, **_k: Reader(answer))


def records(folder: Path) -> dict[str, dict[str, Any]]:
    return {p.stem[-6:]: json.loads(p.read_text()) for p in (folder / "out").glob("*.json")}


async def test_every_question_then_both_searches_side_by_side(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def answer(question: str) -> str:
        if "Burj Khalifa" in question:
            return "nothing looked up"
        if "Ljubljana" in question:
            return "It is the Danube."
        return f"1937 [postgresql.org]({SITE}) [made up](https://made.example/up)"

    use(script, monkeypatch, answer)
    await script.ask_all("gpt-sol", ["own"], set())
    await script.ask_all("gpt-sol", ["tavily", "own"], {1, 4})
    script.report()

    seen = records(tmp_path)
    assert len(seen) == len(script.QUESTIONS) + 2
    right = seen["own-01"]
    assert (right["verdict"], right["cause"]) == ("right", "")
    assert (right["searches"], right["pages_read"], right["cards"]) == (1, 1, [])
    assert right["cited_unseen"] == ["https://made.example/up"]
    assert seen["own-02"]["cause"] == "the model: it never searched or read a page"
    assert seen["own-04"]["cause"] == "Enzo: the right answer was in nothing it showed"
    assert seen["ily-04"]["cause"] == "Tavily: the right answer was in nothing it showed"
    assert seen["own-06"]["verdict"] == "for a person to judge"
    text = (tmp_path / "out" / "report.md").read_text()
    assert "| own | 26 | 1 | " in text
    assert "| tavily | 2 | 1 | " in text
    assert "- 4. own, WRONG: Enzo: the right answer was in nothing it showed" in text


async def test_an_answer_it_was_shown_and_got_wrong_is_the_models(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use(script, monkeypatch, lambda _q: "It opened in 1936.")
    await script.ask_all("gpt-sol", ["own"], {1})
    assert records(tmp_path)["own-01"]["cause"] == (
        "the model: the right answer was in what it was shown"
    )


async def test_the_accounts_search_runs_on_the_fast_model_as_in_the_app(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[str] = []

    def build(cfg: Any, *_a: Any, **_k: Any) -> Reader:
        built.append(cfg.model)
        return Reader(lambda _q: "1937")

    monkeypatch.setattr(script, "build_brain", build)
    await script.ask_all("gpt-sol", ["own"], {1})
    models = load_config(None).brains
    assert set(built) == {models["gpt-sol"].model, models["gpt-luna"].model}


async def test_a_miss_with_no_internet_shows_what_failed(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def down(_request: httpx2.Request) -> httpx2.Response:
        msg = "no route"
        raise httpx2.ConnectError(msg)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(down))
    monkeypatch.setattr(script, "public_client", lambda _s: client)
    use(script, monkeypatch, lambda _q: "I could not look.")
    await script.ask_all("gpt-sol", ["own"], {1})
    cause = records(tmp_path)["own-01"]["cause"]
    assert cause.startswith("Enzo, or the internet: every search and page failed (")
    assert "web search got no answer from" in cause


async def test_at_the_ais_limit_the_run_ends_and_later_goes_on_there(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    limit = RateLimitError("limit", provider="fake", model="scripted-1")
    use(script, monkeypatch, lambda q: limit if "Burj Khalifa" in q else "1937")
    await script.ask_all("gpt-sol", ["own"], {1, 2, 4})
    assert set(records(tmp_path)) == {"own-01"}
    assert "STOPPED at 02 own: the AI did not answer (rate_limit)" in capsys.readouterr().out

    use(script, monkeypatch, lambda _q: "828 metres")
    await script.ask_all("gpt-sol", ["own"], {1, 2, 4})
    assert set(records(tmp_path)) == {"own-01", "own-02", "own-04"}


async def test_every_source_is_asked_once_and_its_raw_answer_kept(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    await script.sources()
    out = capsys.readouterr().out
    assert "FAILED" not in out.split("Mwmbl")[0]
    for name in ("Wikipedia", "Hacker News", "Stack Overflow", "GitHub", "GDELT", "arXiv"):
        assert f"ok {name}" in out
    assert len(list((tmp_path / "out" / "raw").iterdir())) >= 8


async def test_the_research_says_whether_its_links_were_read(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    played: Web,
) -> None:
    pages = {CADENCE_URL: "every year, in October", SUPPORT_URL: "two years, then five"}
    hits = [{"title": f"Python release cadence {u}", "url": u, "points": 1} for u in pages]
    played.answers["hn.algolia.com"] = {"hits": hits}
    for url, fact in pages.items():
        text = (
            f"<html><body><article><p>Python has its releases {fact}. {'So. ' * 99}</p></article>"
        )
        played.answers[httpx2.URL(url).host] = httpx2.Response(
            200, headers={"content-type": "text/html"}, content=text.encode()
        )
    monkeypatch.setattr(script, "build_brain", lambda *_a, **_k: SuiteAgent(GOOD))
    await script.research("gpt-sol")
    out = capsys.readouterr().out
    assert out.count("PASSED: ") == 2
    assert "NOT PASSED" not in out
    assert "0 cards beside the plan's own" in out
    report = (tmp_path / "out" / "research-gpt-sol.md").read_text()
    assert CADENCE_URL in report
    assert SUPPORT_URL in report
