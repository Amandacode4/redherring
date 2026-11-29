"""Promoter sales: bulk deals traced to the share count, the stated reason quoted, and the
severity rule (specific stated purpose -> MEDIUM; unexplained or general aim -> by size)."""

import datetime as dt

from redherring.analysis.say_vs_do import (
    attach_sale_evidence,
    is_sale_statement,
    sale_reason,
    severity_for,
)
from redherring.models import Citation, DocType, Document, InsiderAction, Severity

OLA = (
    "Dear Sir/ Madam, please find enclosed the statement. Company Statement: Ola Electric "
    "founder-promoter has undertaken a one-time, limited monetisation of a small portion of his "
    "personal stake to fully repay a promoter level loan amounting to INR 260 crore. With this, "
    "all of the previously pledged 3.93% shares will be released."
)
FILA_2024 = (
    "The Placement is aimed at increasing the Company's free float, help enhancing its shares' "
    "liquidity and attracting new investors in the share capital. No action has been taken that "
    "would permit an offering in any jurisdiction where action for that purpose is required."
)


def _sale(sold=2.19, reason=None):
    return InsiderAction(
        action="promoter_stake_decrease", actor="Promoter & promoter group",
        date=dt.date(2025, 12, 31), since=dt.date(2025, 9, 30), pct_of_equity=sold,
        sold_pct=sold, dilution_pct=0.0, shares=96_460_454, stated_reason=reason,
        citation=Citation(source_doc="shp", doc_type=DocType.SHAREHOLDING_PATTERN),
    )  # fmt: skip


def test_sale_reason_quotes_specific_purpose():
    r = sale_reason(OLA)
    assert r.startswith("Ola Electric founder-promoter") and "repay a promoter level loan" in r


def test_sale_reason_general_aim_and_no_boilerplate():
    assert sale_reason(FILA_2024).startswith("The Placement is aimed at increasing")
    assert sale_reason("No action that would permit an offering in any jurisdiction.") is None


def test_severity_specific_reason_is_medium_unexplained_is_high():
    assert severity_for(_sale(reason=sale_reason(OLA))) == (
        Severity.MEDIUM, "shares sold, reason stated")  # fmt: skip
    assert severity_for(_sale()) == (Severity.HIGH, "shares sold")
    assert severity_for(_sale(reason=sale_reason(FILA_2024)))[0] == Severity.HIGH


def test_attach_sale_evidence_traces_bulk_deals_and_quotes_statement():
    a = _sale()
    deals = [
        {"kind": "bulk", "date": dt.date(2025, 12, d), "client": "BHAVISH AGGARWAL",
         "side": "SELL", "qty": q, "price": p, "url": None}
        for d, q, p in [(16, 26_256_748, 34.99), (17, 41_903_706, 33.96), (18, 28_300_000, 31.9)]
    ]  # fmt: skip
    doc = Document(doc_type=DocType.QUARTERLY_RESULTS, date=dt.date(2025, 12, 16),
                   title="General Updates: Company Statement dated December 16, 2025")  # fmt: skip
    attach_sale_evidence(a, deals, [(doc, OLA)])
    assert "total 96,460,454 (equals the fall in promoter-group shares)" in a.detail
    assert "repay a promoter level loan" in a.stated_reason
    assert len(a.evidence) == 2


def test_sale_statement_titles():
    assert is_sale_statement("General Updates: Company Statement dated December 16, 2025")
    assert is_sale_statement("Intimation of Press Release by FILA, Foreign Corporate Promoter")
    assert not is_sale_statement("Press Release: Ola Electric launches a new scooter")
