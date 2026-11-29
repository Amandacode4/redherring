"""RedHerring MCP server: tool registration.

Uses the official `mcp` Python SDK v2, where `FastMCP` was renamed `MCPServer`.
Tools are thin wrappers; real logic lives in sources/, parsing/ and analysis/.
"""

from __future__ import annotations

import hashlib
from importlib.resources import files
from pathlib import Path

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from redherring import concalls, ipo_money, jobs, lookup, prospectus, report_card
from redherring.models import (
    FindCompanyResult,
    IpoMoneyTrail,
    PromiseLedger,
    PromiseScorecard,
    ProspectusScan,
    ReportCard,
    SayVsDo,
    ToneDrift,
)

INSTRUCTIONS = """\
RedHerring does forensic due diligence on Indian listed companies. It reads a company's
IPO prospectus (DRHP/RHP) and its earnings-call transcripts, then reports red flags,
management promises and whether they were kept, insider actions vs management talk,
and where IPO money went. Start with `find_company`. Every finding carries a citation;
quote it. Numbers come from deterministic code. Never turn findings into buy/sell advice.
"""

# All tools only read public filings.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)

# MCP Apps: company_report_card is bound to an interactive card rendered by the host.
# Clients without Apps support still get the full structured result (graceful fallback).
# The URI carries a hash of the HTML: hosts (Claude) cache UI resources by URI, so a
# changed card gets a new URI and is fetched fresh instead of an old copy being reused.
_REPORT_CARD_HTML = files("redherring.ui").joinpath("report_card.html").read_text(encoding="utf-8")
REPORT_CARD_URI = (
    "ui://redherring/report-card-"
    + hashlib.sha256(_REPORT_CARD_HTML.encode()).hexdigest()[:8]
    + ".html"
)
apps = Apps()
apps.add_html_resource(
    REPORT_CARD_URI,
    _REPORT_CARD_HTML,
    name="RedHerring report card",
    description="Risk gauge, promise timeline, IPO money bars and cited findings.",
    prefers_border=True,
)


def find_company(query: str) -> FindCompanyResult:
    """Look up an Indian listed company by name, NSE symbol or BSE code.

    Returns the canonical company record and the documents RedHerring can analyse
    (prospectus, concall transcripts, shareholding, pledge and utilisation filings).
    `notes` explains any source that was unavailable and what was used instead.
    """
    return jobs.run_or_defer(("find", query.lower()), lambda: lookup.find_company(query),
                             FindCompanyResult, query, eta_s=30)  # fmt: skip


def scan_prospectus(company: str, pdf_path: str | None = None) -> ProspectusScan:
    """Scan a company's IPO prospectus (DRHP/RHP) for red flags, with page citations.

    Args:
        company: Company name or symbol (as resolved by find_company).
        pdf_path: Optional local path to a DRHP/RHP/prospectus PDF. Use it when SEBI is
            unreachable or to scan a document not on SEBI's site.

    Each flag has a severity, a plain-language finding, the numbers behind it (computed in
    code from the document) and page citations (PDF page + printed page number).
    `checks_skipped` lists checks that could not run and why.
    """
    return jobs.run_or_defer(
        ("scan", company.lower(), pdf_path),
        lambda: prospectus.scan_prospectus(company, pdf_path),
        ProspectusScan, company, eta_s=300,
    )  # fmt: skip


def extract_promises(company: str, quarters: int = 8) -> PromiseLedger:
    """Extract forward-looking management promises from recent earnings-call transcripts.

    Args:
        company: Company name or symbol.
        quarters: How many recent quarters of concalls to read (default 8).

    Each promise is a management quote with metric, target and deadline pulled out by
    pattern, cited to the quarter's transcript.
    """
    return jobs.run_or_defer(("promises", company.lower(), quarters),
                             lambda: concalls.extract_promises(company, quarters),
                             PromiseLedger, company)  # fmt: skip


def check_promises(company: str) -> PromiseScorecard:
    """Mark each extracted promise as kept, missed, dropped, pending or unverified.

    Kept/missed compare the target with numbers management later reported on calls,
    computed in code, with both quotes cited.
    """
    return jobs.run_or_defer(("check", company.lower()), lambda: concalls.check_promises(company),
                             PromiseScorecard, company)  # fmt: skip


def tone_drift(company: str) -> ToneDrift:
    """Score hedging language per quarter in concalls and show phrases illustrating the shift."""
    return jobs.run_or_defer(("tone", company.lower()), lambda: concalls.tone_drift(company),
                             ToneDrift, company)  # fmt: skip


def say_vs_do(company: str) -> SayVsDo:
    """Find confident concall statements made near promoter stake falls, pledges or sales.

    Uses quarterly shareholding filings and exchange disclosures. A stake fall may be
    dilution rather than selling; each finding says so where relevant.
    """
    return jobs.run_or_defer(("svd", company.lower()), lambda: concalls.say_vs_do(company),
                             SayVsDo, company)  # fmt: skip


def trace_ipo_money(company: str) -> IpoMoneyTrail:
    """Compare the prospectus's stated objects of the issue with reported utilisation.

    Uses the Regulation 32 statements of deviation filed each quarter. Notes say when
    the issue was entirely an offer for sale (nothing to trace) or a table was unreadable.
    """
    return jobs.run_or_defer(("money", company.lower()), lambda: ipo_money.trace_ipo_money(company),
                             IpoMoneyTrail, company)  # fmt: skip


@apps.tool(resource_uri=REPORT_CARD_URI, annotations=READ_ONLY)
def company_report_card(company: str) -> ReportCard:
    """Combined prospectus risk score, management credibility score and top cited findings.

    Runs every other tool. Scores use simple published formulas (see `notes`).
    """
    return jobs.run_or_defer(
        ("card", company.lower()),
        lambda: report_card.company_report_card(company),
        ReportCard, company, eta_s=600,
    )  # fmt: skip


mcp = MCPServer(name="redherring", instructions=INSTRUCTIONS, version="0.1.0", extensions=[apps])
for _fn in (
    find_company,
    scan_prospectus,
    extract_promises,
    check_promises,
    tone_drift,
    say_vs_do,
    trace_ipo_money,
):
    mcp.add_tool(_fn, annotations=READ_ONLY)


@mcp.custom_route("/health", methods=["GET"])
async def health(_request):  # noqa: ANN001, ANN201 - Starlette handler
    import os

    from starlette.responses import JSONResponse

    commit = os.environ.get("RENDER_GIT_COMMIT", "")[:7] or None  # set by Render on deploy
    return JSONResponse(
        {"status": "ok", "server": "redherring", "version": "0.1.0", "commit": commit}
    )


_DIAG: dict = {}


@mcp.custom_route("/diagnostics", methods=["GET"])
async def diagnostics(_request):  # noqa: ANN001, ANN201 - Starlette handler
    """Which public sources answer from this host (cached 10 min; not linked anywhere)."""
    import asyncio
    import os
    import time

    from starlette.responses import JSONResponse

    from redherring.sources.probe import run_probes

    if not _DIAG or time.time() - _DIAG["at"] > 600:
        _DIAG.update(at=time.time(), results=await asyncio.to_thread(run_probes))
    import resource

    mem = {"peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
    try:  # Linux: current RSS
        rss = Path("/proc/self/statm").read_text().split()[1]
        mem["rss_mb"] = round(int(rss) * os.sysconf("SC_PAGE_SIZE") / 1e6)
    except OSError:
        pass
    return JSONResponse({"checked_at": _DIAG["at"], "memory": mem, "results": _DIAG["results"]})


def main(argv: list[str] | None = None) -> None:
    """`redherring` (stdio, for Claude Desktop) or `redherring --transport http` (remote).

    Remote mode serves streamable HTTP at /mcp. Set REDHERRING_ALLOWED_HOSTS to the public
    hostname(s) (comma-separated) so DNS-rebinding protection accepts requests for them.
    """
    import argparse
    import os

    from mcp.server.transport_security import TransportSecuritySettings

    ap = argparse.ArgumentParser(prog="redherring")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args(argv)
    if args.transport == "stdio":
        mcp.run()
        return
    hosts = [h.strip() for h in os.environ.get("REDHERRING_ALLOWED_HOSTS", "").split(",") if h]
    security = None
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        if hosts:
            security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=hosts + [f"{h}:*" for h in hosts],
            )
        else:
            print(
                "warning: REDHERRING_ALLOWED_HOSTS not set; DNS-rebinding protection off",
                flush=True,
            )
            security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    mcp.run(
        "streamable-http",
        host=args.host,
        port=args.port,
        stateless_http=True,
        transport_security=security,
    )


if __name__ == "__main__":
    main()
