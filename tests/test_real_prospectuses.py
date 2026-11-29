"""Regression tests on the real demo prospectuses (skipped if not downloaded).

Expected values were checked by hand against the documents' text. To run, download the
demo prospectuses first (e.g. call scan_prospectus once per demo company).
"""

import glob
from functools import cache

import pytest

from redherring.analysis.red_flags import run_checks
from redherring.models import DocType
from redherring.prospectus import parse_offer_document


@cache
def _parsed(slug):
    paths = glob.glob(f"data/cache/{slug}/prospectus/*.pdf")
    if not paths:
        pytest.skip(f"{slug} prospectus not cached")
    from pathlib import Path

    data, _ = parse_offer_document(Path(paths[0]), slug, DocType.PROSPECTUS, None)
    return data


def test_ideaforge():
    d = _parsed("ideaforge-technology")
    assert d.financials.items["revenue"].values["FY2023"] == pytest.approx(186.007)
    assert d.financials.items["pat"].values["FY2023"] == pytest.approx(31.988)
    assert d.financials.items["cfo"].values["FY2023"] == pytest.approx(-53.23)
    assert d.offer.fresh_issue_cr == pytest.approx(240.0)
    assert d.offer.ofs_cr == pytest.approx(327.245)
    assert d.objects.debt_repayment_cr == pytest.approx(50.0)
    assert d.contingent.total_cr == pytest.approx(6.955)
    flags = {r.check_id: r.flag for r in run_checks(d) if r.flag}
    assert flags["profit_without_cash"].severity == "high"


def test_hyundai():
    d = _parsed("hyundai-motor-india")
    assert d.offer.fresh_issue_cr == 0 and d.offer.ofs_cr == pytest.approx(27855.683)
    assert (d.promoter.pre_pct, d.promoter.post_pct) == (100.0, 82.5)
    # litigation counts carry footnote marks ("134@", "1,052^") in the summary table
    assert (d.litigation.cases, round(d.litigation.amount_cr, 1)) == (1199, 6243.1)
    labels = list(d.financials.items["revenue"].values)
    assert labels[:3] == ["3M to 2024-06-30", "3M to 2023-06-30", "FY2024"]


def test_ola():
    d = _parsed("ola-electric-mobility")
    assert d.financials.items["revenue"].values["FY2024"] == pytest.approx(5009.831)
    assert d.financials.items["pat"].values["FY2024"] == pytest.approx(-1584.4)
    assert (d.promoter.pre_pct, d.promoter.post_pct) == (45.14, 36.78)
    assert d.objects.debt_repayment_cr == pytest.approx(800.0)


def test_doms():
    d = _parsed("doms-industries")
    assert d.financials.items["cfo"].values["FY2023"] == pytest.approx(173.263)
    assert d.offer.ofs_cr == pytest.approx(850.0)
    assert (d.promoter.pre_pct, d.promoter.post_pct) == (100.0, 74.96)


# --- companies outside the demo set (docs/coverage.md) --------------------------------


def test_swiggy_no_promoter_and_stated_rpt_total():
    d = _parsed("swiggy")
    assert d.no_promoter and d.promoter is None
    assert (d.selling_investors.pre_pct, d.selling_investors.post_pct) == (63.55, 52.97)
    assert d.rpt.basis == "stated total" and d.rpt.transactions_cr == pytest.approx(241.115)
    assert d.website == "www.swiggy.com"
    assert [round(i.amount_cr, 1) for i in d.objects.items][:3] == [164.8, 755.4, 423.3]
    ids = {r.flag.id for r in run_checks(d) if r.flag}
    assert "promoter_drop" not in ids and "rpt_vs_revenue" not in ids


def test_zomato_no_promoter():
    d = _parsed("eternal")
    assert d.no_promoter and d.promoter is None


def test_lender_skips_leverage_check():
    d = _parsed("bajaj-housing-finance")
    assert d.is_lender
    debt = next(r for r in run_checks(d) if r.check_id == "debt_vs_proceeds")
    assert debt.flag is None and "lender" in debt.skipped
