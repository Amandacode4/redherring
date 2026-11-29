import asyncio

from redherring.server import mcp

EXPECTED_TOOLS = {
    "find_company",
    "scan_prospectus",
    "extract_promises",
    "check_promises",
    "tone_drift",
    "say_vs_do",
    "trace_ipo_money",
    "company_report_card",
}


def test_all_tools_registered():
    tools = asyncio.run(mcp.list_tools())
    assert {t.name for t in tools} == EXPECTED_TOOLS


def test_tools_are_read_only_with_output_schema():
    for t in asyncio.run(mcp.list_tools()):
        assert t.annotations.read_only_hint is True
        assert t.output_schema is not None, t.name
        assert "disclaimer" in t.output_schema["properties"]


def test_report_card_is_an_mcp_app():
    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    from redherring.server import REPORT_CARD_URI

    uri = tools["company_report_card"].meta["ui"]["resourceUri"]
    assert uri == REPORT_CARD_URI and uri.startswith("ui://redherring/report-card-")
    [res] = asyncio.run(mcp.list_resources())
    assert res.mime_type == "text/html;profile=mcp-app"
    html = asyncio.run(mcp.read_resource(uri))
    body = html[0].content if hasattr(html[0], "content") else html[0].text
    assert "ui/notifications/tool-result" in body and "<script src" not in body


def test_report_card_shows_data_as_of():
    from pathlib import Path

    from redherring.models import ReportCard

    assert "data_as_of" in ReportCard.model_fields
    html = (Path(__file__).parents[1] / "src/redherring/ui/report_card.html").read_text()
    assert "d.data_as_of" in html and "Data as of" in html


def test_partial_only_when_output_is_missing():
    from redherring.concalls import _Notes, _status
    from redherring.models import ResponseStatus

    ts = [object()]
    notes = _Notes(["Live fetch failed (403); using bundled snapshot from 2026-11-28.",
                    "8 figures differed between filings and were not used."])  # fmt: skip
    assert _status(ts, notes) == ResponseStatus.OK
    notes.missing = 1  # a listed transcript couldn't be analysed
    assert _status(ts, notes) == ResponseStatus.PARTIAL


def test_card_shows_snapshot_date():
    from pathlib import Path

    from redherring.models import ReportCard

    assert "snapshot_date" in ReportCard.model_fields
    html = (Path(__file__).parents[1] / "src/redherring/ui/report_card.html").read_text()
    assert "d.snapshot_date" in html
