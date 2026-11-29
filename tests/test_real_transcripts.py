"""Every transcript the exchange lists for a demo company must map to a quarter and be
accounted for (parsed, duplicate, website-only or failed with a reason). Skips offline."""

import glob

import pytest

from redherring.sources.exchange import find_demo_manifest
from redherring.sources.transcripts import load_transcripts_with_coverage


@pytest.mark.parametrize("symbol", ["OLAELEC", "HYUNDAI", "IDEAFORGE", "DOMS"])
def test_every_transcript_maps_to_a_quarter(symbol):
    company = find_demo_manifest(symbol).company
    slug = symbol.lower()
    if not glob.glob(f"data/cache/{slug}/nse_announcements/announcements.json"):
        pytest.skip("announcements not cached")
    ts, notes, cov = load_transcripts_with_coverage(company, None)
    assert cov, "no transcripts listed"
    for c in cov:
        # a filing we couldn't download (offline here) has no quarter yet, but must be
        # reported with its reason; everything read must map to a quarter
        if c.status != "failed":
            assert c.quarter, f"{symbol} transcript filed {c.filed} has no quarter"
        assert c.status in {"parsed", "duplicate", "website_only", "failed"}
        if c.status in {"website_only", "failed"}:
            assert c.detail and c.detail in notes, "a skipped transcript must be in notes"
    quarters = [t.quarter for t in ts]
    assert len(quarters) == len(set(quarters))


def test_ola_has_no_gaps():
    company = find_demo_manifest("OLAELEC").company
    if not glob.glob("data/cache/olaelec/nse_announcements/announcements.json"):
        pytest.skip("announcements not cached")
    ts, _, _ = load_transcripts_with_coverage(company, None)
    assert [t.quarter for t in ts] == [
        "Q1FY25", "Q2FY25", "Q3FY25", "Q4FY25", "Q1FY26", "Q2FY26",
        "Q3FY26", "Q4FY26", "Q1FY27", "Q2FY27",
    ]  # fmt: skip


def test_money_trail_uses_latest_source():
    """Regression for the stale-data bug: Ola's trail must use the Sep 2026 monitoring
    report, not the Dec 2024 deviation statement."""
    import datetime as dt

    from redherring.ipo_money import trace_ipo_money

    if not glob.glob("data/cache/ola-electric-mobility/monitoring/*.pdf"):
        pytest.skip("monitoring reports not cached")
    r = trace_ipo_money("OLAELEC")
    assert r.as_of == dt.date(2026, 9, 30)
    assert r.as_of_source == "monitoring agency report"
    used = [p.utilised_cr for p in r.history]
    assert used == sorted(used) and len(used) >= 8  # cumulative, one point per quarter
    assert any(o.planned_cr is None for o in r.objects)  # object added after the IPO
