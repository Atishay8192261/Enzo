"""Document tools: read what the user drops in or points at; make sheets and pages (ADR 0042)."""

import json
from pathlib import Path
from typing import Any

import pytest

from enzo.brain import ToolCall
from enzo.documents.tools import document_tools
from enzo.tools.files import FileToolError
from enzo.tools.registry import Tool, ToolRegistry
from tests.documents.samples import docx, pdf


def tools(folder: Path) -> dict[str, Tool[Any, Any]]:
    return {t.name: t for t in document_tools(folder, None)}


def call(name: str, **args: object) -> ToolCall:
    return ToolCall(id=f"c_{name}", name=name, arguments_json=json.dumps(args))


async def test_a_document_in_the_enzo_folder_is_read_without_asking(tmp_path: Path) -> None:
    folder = tmp_path / "Enzo"
    (folder / "Documents").mkdir(parents=True)
    (folder / "Documents" / "lease.pdf").write_bytes(pdf(["Rent: 1200 a month"]))
    read = tools(folder)["read_document"]
    assert read.prepare is not None
    args = read.params(path="Documents/lease.pdf")
    prepared = await read.prepare(args)
    assert not prepared.ask
    outcome = await ToolRegistry([read]).execute(call("read_document", path="Documents/lease.pdf"))
    assert outcome.status == "ok"
    # Outside content: fenced as untrusted data (§12.4).
    assert outcome.result.content.startswith("<untrusted-data")
    assert "Rent: 1200 a month" in outcome.result.content


async def test_a_document_elsewhere_asks_first_with_its_exact_place(tmp_path: Path) -> None:
    folder = tmp_path / "Enzo"
    folder.mkdir()
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "lease.docx").write_bytes(docx())
    read = tools(folder)["read_document"]
    assert read.prepare is not None
    prepared = await read.prepare(read.params(path=str(downloads / ".." / "Downloads/lease.docx")))
    assert prepared.ask
    # Pinned to the real file: the approval covers exactly that one.
    assert prepared.args.path == str(downloads / "lease.docx")
    assert prepared.summary == f"Read {downloads / 'lease.docx'} from your computer"
    done = await read.handler(prepared.args)
    assert "The rent is 1200 per month." in done.text


@pytest.mark.parametrize("name", ["id_ed25519", "vault.json", "notes.sqlite"])
async def test_nothing_but_a_document_is_read_from_elsewhere(tmp_path: Path, name: str) -> None:
    secret = tmp_path / name
    secret.write_text("secret")
    read = tools(tmp_path / "Enzo")["read_document"]
    assert read.prepare is not None
    with pytest.raises(Exception, match="not a document Enzo reads"):
        await read.prepare(read.params(path=str(secret)))


async def test_enzo_s_own_hidden_folder_stays_out_of_reach(tmp_path: Path) -> None:
    folder = tmp_path / "Enzo"
    (folder / ".enzo").mkdir(parents=True)
    (folder / ".enzo" / "x.pdf").write_bytes(pdf(["hidden"]))
    read = tools(folder)["read_document"]
    assert read.prepare is not None
    for path in (".enzo/x.pdf", str(folder / ".enzo" / "x.pdf")):
        with pytest.raises(Exception, match="internal folder"):
            await read.prepare(read.params(path=path))


async def test_a_sheet_and_a_page_are_made_in_the_folder_and_go_with_the_reply(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "Enzo"
    registry = ToolRegistry(document_tools(folder, None))
    sheet = call(
        "create_sheet", path="trip/budget.csv", columns=["Item", "Cost"], rows=[["Hotel", 300]]
    )
    page = call("create_web_page", path="trip/plan.html", title="Lisbon", markdown="## Day 1\nWalk")
    for c in (sheet, page):
        outcome = await registry.execute(c)
        assert outcome.status == "ok", outcome.result.content
    assert (folder / "trip" / "budget.csv").read_bytes() == b"Item,Cost\r\nHotel,300\r\n"
    assert "<h2>Day 1</h2>" in (folder / "trip" / "plan.html").read_text()
    assert registry.delivered(sheet) == "trip/budget.csv"
    assert registry.delivered(page) == "trip/plan.html"
    # Made once: never overwritten by a second call.
    again = await registry.execute(sheet)
    assert again.status == "failed"
    assert "already exists" in again.result.content


async def test_a_sheet_must_be_csv_and_its_rows_fit_its_columns(tmp_path: Path) -> None:
    registry = ToolRegistry(document_tools(tmp_path, None))
    wrong = await registry.execute(call("create_sheet", path="a.xlsx", columns=["A"], rows=[]))
    assert wrong.status == "invalid_arguments"
    wide = await registry.execute(
        call("create_sheet", path="a.csv", columns=["A"], rows=[["1"], ["1", "2"]])
    )
    assert wide.status == "failed"
    assert "row 2 has more cells" in wide.result.content
    assert not (tmp_path / "a.csv").exists()


async def test_in_the_hosted_demo_nothing_outside_the_enzo_folder_is_read(
    tmp_path: Path,
) -> None:
    """A visitor approves their own reads (ADR 0103): another visitor's folders, or the demo
    machine's, are not theirs to approve."""
    folder = tmp_path / "Enzo"
    (folder / "Documents").mkdir(parents=True)
    (folder / "Documents" / "mine.pdf").write_bytes(pdf(["Mine"]))
    elsewhere = tmp_path / "grace" / "notes.docx"
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(docx())
    read = {t.name: t for t in document_tools(folder, None, outside_ok=False)}["read_document"]
    assert read.prepare is not None
    for path in (str(elsewhere), str(tmp_path / "missing.pdf"), "~/notes.docx"):
        with pytest.raises(FileToolError, match="only documents in the Enzo folder"):
            await read.prepare(read.params(path=path))
        outcome = await ToolRegistry([read]).execute(call("read_document", path=path))
        assert outcome.status == "failed"
        assert "The rent" not in outcome.result.content
    assert not (await read.prepare(read.params(path=str(folder / "Documents/mine.pdf")))).ask
    assert not (await read.prepare(read.params(path="Documents/mine.pdf"))).ask


async def test_a_sheet_saved_as_utf_16_is_read_as_text(tmp_path: Path) -> None:
    (tmp_path / "excel.csv").write_bytes("name;café\n".encode("utf-16"))
    out = await ToolRegistry(document_tools(tmp_path, None)).execute(
        call("read_document", path="excel.csv")
    )
    assert "name;café" in out.result.content
