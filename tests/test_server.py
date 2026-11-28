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
