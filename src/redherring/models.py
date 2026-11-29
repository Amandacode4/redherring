"""Pydantic schemas for every MCP tool output.

These shapes are the public interface (README + demo depend on them), so change them
deliberately. Every finding carries one or more `Citation`s.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

DISCLAIMER = (
    "RedHerring flags items worth checking; it is not investment advice. "
    "Verify against the original filings before making any decision."
)


class DocType(StrEnum):
    DRHP = "drhp"
    RHP = "rhp"
    PROSPECTUS = "prospectus"
    CONCALL_TRANSCRIPT = "concall_transcript"
    INVESTOR_PRESENTATION = "investor_presentation"
    QUARTERLY_RESULTS = "quarterly_results"
    SHAREHOLDING_PATTERN = "shareholding_pattern"
    PLEDGE_DISCLOSURE = "pledge_disclosure"
    MONITORING_AGENCY_REPORT = "monitoring_agency_report"
    DEVIATION_STATEMENT = "deviation_statement"
    INSIDER_DISCLOSURE = "insider_disclosure"  # SAST / PIT disclosures by promoters, insiders


class ResponseStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"  # some sources failed; see `notes`
    NOT_IMPLEMENTED = "not_implemented"  # stub, real logic not built yet
    NOT_FOUND = "not_found"
    PROCESSING = "processing"  # first-time analysis still running; ask again (see `job`)


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Citation(BaseModel):
    source_doc: str = Field(description="Human-readable document name, e.g. 'RHP dated 2024-08-01'")
    doc_type: DocType
    page: int | None = Field(default=None, description="1-based PDF page (what a viewer jumps to)")
    page_label: str | None = Field(default=None, description="Page number printed on the page")
    quarter: str | None = Field(
        default=None, description="Fiscal quarter, e.g. 'Q2FY25' (concalls)"
    )
    url: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def source(self) -> str | None:
        """Where the document came from, read off its URL: SEBI, NSE, BSE or the company's
        own website (named by domain)."""
        if not self.url:
            return None
        host = (urlparse(self.url).hostname or "").lower()
        for key, name in (("sebi.gov.in", "SEBI"), ("nseindia", "NSE"), ("bseindia", "BSE")):
            if key in host:
                return name
        return f"company website ({host.removeprefix('www.')})" if host else None


class Document(BaseModel):
    doc_type: DocType
    title: str
    date: dt.date | None = None
    quarter: str | None = None
    url: str | None = None
    local_path: str | None = Field(default=None, description="Path in data/demo or data/cache")
    source: str | None = Field(
        default=None, description="Where it was found: SEBI, NSE, BSE, company website"
    )


class Company(BaseModel):
    name: str
    nse_symbol: str | None = None
    bse_code: str | None = None
    isin: str | None = None
    listing_date: dt.date | None = None


class JobInfo(BaseModel):
    """A first-time analysis still running in the background."""

    job_id: str
    eta_seconds: int = Field(description="Rough time left")
    elapsed_seconds: int = 0
    done: list[str] = Field(default_factory=list, description="Steps finished so far")


class ToolResponse(BaseModel):
    """Fields shared by every tool response."""

    model_config = ConfigDict(validate_assignment=True)

    status: ResponseStatus = ResponseStatus.OK
    notes: list[str] = Field(
        default_factory=list,
        description="Degradation notices, e.g. 'BSE fetch failed; used cached copy'",
    )
    disclaimer: str = DISCLAIMER
    job: JobInfo | None = Field(
        default=None, description="Set when status is 'processing': ask again for the result"
    )

    @field_validator("notes")
    @classmethod
    def _dedupe_notes(cls, v: list[str]) -> list[str]:
        return [n for n in dict.fromkeys(v) if n]


# --- find_company ---------------------------------------------------------------------


class FindCompanyResult(ToolResponse):
    company: Company | None = None
    documents: list[Document] = Field(default_factory=list)
    candidates: list[Company] = Field(
        default_factory=list, description="Other matches when the query was ambiguous"
    )


# --- scan_prospectus ------------------------------------------------------------------


class RedFlag(BaseModel):
    id: str = Field(description="Stable check id, e.g. 'profit_without_cash'")
    title: str
    severity: Severity
    finding: str = Field(description="Plain-language explanation")
    evidence: dict[str, float | str] = Field(
        default_factory=dict, description="Numbers computed in code that support the finding"
    )
    citations: list[Citation] = Field(default_factory=list)


class ProspectusScan(ToolResponse):
    company: Company | None = None
    document: Document | None = None
    flags: list[RedFlag] = Field(default_factory=list)
    checks_run: list[str] = Field(default_factory=list)
    checks_skipped: dict[str, str] = Field(
        default_factory=dict, description="check id -> reason it couldn't run"
    )


# --- extract_promises / check_promises ------------------------------------------------


class PromiseStatus(StrEnum):
    KEPT = "kept"
    MISSED = "missed"
    DROPPED = "dropped"  # never mentioned again, no outcome reported
    PENDING = "pending"  # deadline not reached yet
    UNVERIFIED = "unverified"  # deadline passed, still discussed, no comparable number found


class Promise(BaseModel):
    id: str
    statement: str = Field(description="Verbatim or near-verbatim quote")
    metric: str | None = Field(default=None, description="e.g. 'revenue growth', 'EBITDA margin'")
    target: str | None = Field(default=None, description="e.g. '25%', '₹500 cr'")
    deadline: str | None = Field(default=None, description="e.g. 'FY26', 'Q3FY25'")
    deadline_inferred: bool = Field(
        default=False, description="True if no time frame was stated and one was assumed"
    )
    speaker: str | None = None
    quarter: str = Field(description="Quarter of the concall where it was said")
    scope: str | None = Field(
        default=None,
        description="Segment or product the target is for, when the question or the "
        "surrounding sentences name one (e.g. 'BESS'); None = company level",
    )
    citation: Citation


class PromiseLedger(ToolResponse):
    company: Company | None = None
    quarters: list[str] = Field(default_factory=list)
    promises: list[Promise] = Field(default_factory=list)


class PromiseCheck(BaseModel):
    promise: Promise
    status: PromiseStatus
    evidence: str
    actual: str | None = Field(default=None, description="Reported outcome, computed in code")
    target_value: float | None = Field(default=None, description="Target, in actual's units")
    actual_value: float | None = Field(default=None, description="Reported value (numeric)")
    lower_is_better: bool = False
    citations: list[Citation] = Field(default_factory=list)

    @property
    def shortfall_pct(self) -> float | None:
        """How far a missed target fell short, as % of the target (0 if met)."""
        t, a = self.target_value, self.actual_value
        if t is None or a is None or t <= 0:
            return None
        gap = (a - t) / t if self.lower_is_better else (t - a) / t
        return round(max(0.0, 100 * gap), 1)


class PromiseScorecard(ToolResponse):
    company: Company | None = None
    checks: list[PromiseCheck] = Field(default_factory=list)
    counts: dict[PromiseStatus, int] = Field(default_factory=dict)


# --- tone_drift -----------------------------------------------------------------------


class QuarterTone(BaseModel):
    quarter: str
    hedging_score: float = Field(
        description="Cautious-language index: weighted hedges per 1,000 words of management "
        "speech (field name kept for compatibility)"
    )
    example_phrases: list[str] = Field(default_factory=list)
    citation: Citation


class ToneDrift(ToolResponse):
    company: Company | None = None
    quarters: list[QuarterTone] = Field(default_factory=list)
    trend: str | None = Field(
        default=None, description="e.g. 'Cautious-language index rose from 1.2 to 3.0 ...'"
    )


# --- say_vs_do ------------------------------------------------------------------------


class InsiderAction(BaseModel):
    action: str = Field(description="'sell', 'pledge', 'pledge_increase', 'buy', ...")
    actor: str
    date: dt.date
    shares: float | None = None
    pct_of_equity: float | None = None
    detail: str | None = Field(
        default=None, description="Stated purpose or terms, quoted from the filing"
    )
    sold_pct: float | None = Field(
        default=None, description="Stake fall not explained by dilution (percentage points)"
    )
    dilution_pct: float | None = Field(
        default=None, description="Stake fall explained by new shares issued (percentage points)"
    )
    since: dt.date | None = Field(default=None, description="Start of the period (stake falls)")
    stated_reason: str | None = Field(
        default=None, description="The company's own stated reason for a sale, quoted"
    )
    citation: Citation
    evidence: list[Citation] = Field(
        default_factory=list, description="Further sources: company statements, bulk deals"
    )


class Contradiction(BaseModel):
    statement: str
    statement_date: dt.date
    statement_citation: Citation
    action: InsiderAction
    days_apart: int
    explanation: str
    severity: Severity = Severity.MEDIUM
    label: str | None = Field(
        default=None,
        description="e.g. 'explained by filing', 'dilution, not selling', 'shares sold'",
    )


class SayVsDo(ToolResponse):
    company: Company | None = None
    contradictions: list[Contradiction] = Field(default_factory=list)
    actions_reviewed: int = 0
    no_promoter: bool = Field(
        default=False,
        description="Shareholding filings show no promoter group, so promoter checks don't apply",
    )
    shareholding_points: int = Field(
        default=0, description="Quarterly shareholding filings read (0 = no data)"
    )


# --- trace_ipo_money ------------------------------------------------------------------


class ObjectUtilisation(BaseModel):
    object: str = Field(description="Stated object of the issue")
    description: str | None = Field(
        default=None, description="How the monitoring agency report describes it"
    )
    planned_cr: float | None = Field(
        default=None, description="₹ crore, per prospectus (None = object added after the IPO)"
    )
    revised_cr: float | None = Field(
        default=None, description="₹ crore, current allocation per the latest report"
    )
    utilised_cr: float | None = Field(
        default=None, description="₹ crore, cumulative, per the latest report"
    )
    deviation_cr: float | None = Field(
        default=None, description="revised_cr - planned_cr (non-zero = the plan was changed)"
    )
    as_of: dt.date | None = None
    planned_by: str | None = None  # deprecated: use as_of
    citations: list[Citation] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def short_name(self) -> str:
        """A short label for the object ("Battery cell plant (OCT)", "R&D"); the full legal
        wording stays in `object`."""
        from redherring.analysis.verdicts import short_object_name

        return short_object_name(self.object, self.description)


class UtilisationPoint(BaseModel):
    quarter_ended: dt.date
    utilised_cr: float = Field(description="Cumulative utilisation of net proceeds")
    allocated_cr: float | None = None
    source_doc: str
    url: str | None = None


class IpoMoneyTrail(ToolResponse):
    company: Company | None = None
    fresh_issue_cr: float | None = None
    ofs_cr: float | None = None
    objects: list[ObjectUtilisation] = Field(default_factory=list)
    deviations_reported: list[str] = Field(default_factory=list)
    as_of: dt.date | None = Field(
        default=None, description="Quarter end of the most recent utilisation disclosure used"
    )
    as_of_source: str | None = None
    history: list[UtilisationPoint] = Field(
        default_factory=list, description="Cumulative utilisation by quarter, oldest first"
    )
    plan_change_citations: list[Citation] = Field(default_factory=list)


# --- company_report_card --------------------------------------------------------------


class Finding(BaseModel):
    source_tool: str
    summary: str
    severity: Severity
    citations: list[Citation] = Field(default_factory=list)


class TimelinePoint(BaseModel):
    quarter: str
    status: PromiseStatus
    metric: str | None = None
    target: str | None = None


class Verdict(BaseModel):
    """One plain-language answer at the top of the report card, from published rules."""

    area: str = Field(description="guidance | money | insiders | prospectus")
    question: str
    label: str = Field(description="e.g. 'Mixed', 'Mostly changed', 'Not applicable'")
    level: str = Field(description="good | mixed | bad | na (for colour)")
    reason: str = Field(description="One line, plain English, with numbers in context")
    supporting: str | None = Field(default=None, description="The score behind it, explained")


class PlainFinding(BaseModel):
    """A finding rewritten for a general reader: what happened, why it matters, source."""

    area: str
    severity: Severity
    what: str = Field(description="One plain sentence: what happened")
    why: str = Field(description="Why it matters")
    citations: list[Citation] = Field(default_factory=list)


class SourceDate(BaseModel):
    """How fresh one input is: the newest filing of that kind that was used."""

    source: str = Field(description="e.g. 'Latest earnings call', 'IPO money report'")
    as_of: dt.date | None = None
    detail: str | None = None


class ReportCard(ToolResponse):
    company: Company | None = None
    prospectus_risk_score: float | None = Field(
        default=None, description="0 (clean) to 100 (many serious flags)"
    )
    management_credibility_score: float | None = Field(
        default=None, description="0 (promises rarely kept) to 100 (consistently kept)"
    )
    top_findings: list[Finding] = Field(default_factory=list)
    # For the visual card (optional; added in Phase 6, existing fields unchanged)
    promise_counts: dict[PromiseStatus, int] = Field(default_factory=dict)
    promise_timeline: list[TimelinePoint] = Field(default_factory=list)
    ipo_objects: list[ObjectUtilisation] = Field(default_factory=list)
    ipo_as_of: dt.date | None = None
    ipo_as_of_source: str | None = None
    ipo_history: list[UtilisationPoint] = Field(default_factory=list)
    tone: list[QuarterTone] = Field(default_factory=list)
    data_as_of: list[SourceDate] = Field(
        default_factory=list, description="Newest filing used, per source"
    )
    verdicts: list[Verdict] = Field(default_factory=list, description="Read these first")
    what_it_means: list[str] = Field(default_factory=list)
    what_to_check: list[str] = Field(default_factory=list)
    findings: list[PlainFinding] = Field(
        default_factory=list, description="Plain-language findings grouped by verdict area"
    )
    snapshot_date: dt.date | None = Field(
        default=None,
        description="Set when live exchange data was unreachable and the bundled snapshot "
        "(dated) was used instead",
    )
