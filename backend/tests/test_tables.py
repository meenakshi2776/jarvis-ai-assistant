import json

import pytest

from app.ai import engine
from app.ai.providers import ProviderError, TextDelta, ToolCall
from app.services import tables
from tests.test_attachments import add, office

SALES = b"Date,Region,Amount\n" + b"".join(
    f'2026-01-{i % 28 + 1:02},{"North" if i % 3 else "South"},"1,{i:03}.50"\n'.encode()
    for i in range(900)
)


def test_numbers_as_people_write_them():
    read = {"1,234.50": 1234.5, "₹1,23,456": 123456, "(200)": -200, "15%": 15, "-3": -3,
            "2026-01-01": None, "N/A": None, "": None, "1e9999": None}  # fmt: skip
    assert {k: tables.number(k) for k in read} == read


def test_overview_is_short_and_exact():
    text = tables.overview("sales.csv", SALES)
    assert "900 data rows" in text and len(text) < 1500
    assert f"total {sum(1000.5 + i for i in range(900)):.0f}" in text
    assert "North (600), South (300)" in text


def test_analyse():
    def run(*args, **kw):
        return tables.analyse("sales.csv", SALES, *args, **kw)

    by = {r["Region"]: r["value"] for r in run("sum", "amount", group_by="region")["results"]}
    assert by["South"] == sum(1000.5 + i for i in range(0, 900, 3))
    only = run("count", where_column="Region", where_value="south")
    assert only["results"][0]["value"] == 300
    with pytest.raises(tables.TableError, match="Columns: Date, Region, Amount"):
        run("sum", "price")
    with pytest.raises(tables.TableError, match="no numbers"):
        run("sum", "Region")
    semicolons = tables.analyse("x.csv", b"a;b\nx;2\ny;3\n", "sum", "b")
    assert semicolons["results"][0]["value"] == 5


def test_excel_keeps_empty_cells_in_place():
    cells = '<c r="A1" t="inlineStr"><is><t>Item</t></is></c><c r="C1" t="inlineStr"><is><t>Cost</t></is></c>'
    sheet = office(
        xl__worksheets__sheet1=f'<w><row>{cells}</row><row><c r="C2"><v>7</v></c></row></w>'
    )
    assert tables.load("x.xlsx", sheet) == (["Item", "Column 2", "Cost"], [["", "", "7"]])


def test_chat_gets_the_overview_and_exact_results(alice, bob, model):
    doc = add(alice, "sales.csv", SALES)
    args = {"document_id": doc["id"], "operation": "average", "column": "Amount"}
    model.rounds = [[ToolCall("1", "analyse_table", json.dumps(args))], [TextDelta("Done.")]]
    r = alice.post("/api/chat", {"text": "summarise this", "attachments": [doc["id"]]}).json()
    sent = model.seen[0]["messages"][-1]["content"]
    assert "900 data rows" in sent and len(sent) < 2000
    tool = r["message"]["tools"][0]
    assert tool["status"] == "succeeded" and "1450" in tool["result"]
    model.rounds = [[ToolCall("1", "analyse_table", json.dumps(args))], [TextDelta("No.")]]
    add(bob, "own.csv", b"a,b\n1,2\n")
    other = bob.post("/api/chat", {"text": "x"}).json()["message"]["tools"][0]
    assert other["status"] == "failed" and "Nothing with that id" in other["result"]


def test_requests_fit_the_limit():
    old = [{"role": r, "content": "word " * 400} for r in ("user", "assistant") * 5]
    now = [
        {"role": "user", "content": "the question"},
        {"role": "assistant", "content": "", "tool_calls": [ToolCall("a", "t", "{}")]},
        {"role": "tool", "id": "a", "content": "12,345 " * 5000},
    ]
    out = engine.fit("system", old + now, [], 3000)
    assert sum(map(engine._size, out)) <= 3000
    assert out[0]["role"] == "user" and [m["role"] for m in out[-3:]] == [
        "user",
        "assistant",
        "tool",
    ]
    assert out[-3]["content"] == "the question" and "Shortened" in out[-1]["content"]
    assert len(now[2]["content"]) == 35000  # the original is untouched
    assert engine.fit("s", now[:1], [], 3000) == now[:1]


def test_too_large_is_sent_again_smaller(alice, model):
    doc = add(alice, "long.txt", b"Some words in a file. " * 2000)
    model.rounds = [[ProviderError("large", 413)], [TextDelta("Summary.")]]
    r = alice.post("/api/chat", {"text": "x" * 5000, "attachments": [doc["id"]]})
    assert r.status_code == 200
    first, second = (len(s["messages"][-1]["content"]) for s in model.seen)
    assert second < first


def test_small_tables_are_shown_whole_and_large_ones_can_be_read(alice, model):
    rows = [
        f"{i},2026-12-0{i % 4 + 1},Message number {i} about a delayed flight" for i in range(1, 13)
    ]
    small = add(alice, "tickets.csv", ("id,date,message\n" + "\n".join(rows)).encode())
    model.rounds = [[TextDelta("ok")]]
    alice.post("/api/chat", {"text": "summarise this", "attachments": [small["id"]]})
    sent = model.seen[0]["messages"][-1]["content"]
    assert all(f"Message number {i} about" in sent for i in range(1, 13)) and "theme" in sent
    large = add(alice, "sales.csv", SALES)
    call = ToolCall("1", "read_document", json.dumps({"document_id": large["id"]}))
    model.rounds = [[call], [TextDelta("ok")]]
    tool = alice.post("/api/chat", {"text": "x"}).json()["message"]["tools"][0]
    assert tool["status"] == "succeeded" and "2026-01-01,South" in tool["result"]
