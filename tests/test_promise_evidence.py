"""Promise extraction (units, labels, ranges, deadlines) and settling promises from the
KPI tables in investor presentations."""

import datetime as dt
from pathlib import Path

import pymupdf

from redherring.analysis import promises as P
from redherring.models import PromiseStatus
from redherring.parsing.presentation import KpiPoint, parse_presentation
from redherring.parsing.transcript import Transcript, Turn
from redherring.presentations import PresentationKpis, agree

TODAY = dt.date(2026, 11, 29)


def T(quarter, *lines):
    return Transcript(
        quarter=quarter,
        source_path="x",
        turns=[Turn(speaker="CEO", role="management", text=s, page=3) for s in lines],
    )


def q(sentence):
    return [(x.value, x.unit) for x in P.quantities(sentence)]


# --- quantities -------------------------------------------------------------------------


def test_counts_become_units_with_multipliers():
    assert q("3.25 lakh to 3.75 lakh vehicle sales") == [(325000, "units")]
    assert q("we expect 40,000 to 45,000 orders") == [(40000, "units")]
    assert q("about 3 million to 3.25 million pens a day") == [(3_000_000, "units")]


def test_names_and_other_measures_are_not_quantities():
    assert q("we are bringing out Gen 3 products in January") == []
    assert q("we will deliver our 4680 cell vehicles by Navratri") == []
    assert q("there is a 5% duty that will be saved") == []
    assert q("11% BOM cost reduction") == []
    assert q("EBITDA will break even at that 50,000 unit level") == []


def test_ranges_keep_the_lower_bound_once():
    assert q("capex between INR 200 crores to INR 225 crores") == [(200, "crore")]
    assert q("market share of about 30% 35%") == [(30, "%")]
    assert q("grew 19.2% to INR670 crores") == [(19.2, "%"), (670, "crore")]


def test_unit_must_fit_metric():
    assert P.unit_fits("revenue", "crore") and not P.unit_fits("revenue", "units")
    assert P.unit_fits("volume", "units") and not P.unit_fits("capacity", "crore")
    assert P.unit_fits("gross margin", "%") and not P.unit_fits("gross margin", "crore")


def test_lakh_units_are_volume_not_revenue():
    t = T("Q1FY26", "For the whole year of FY26, we are targeting 3.25 lakh vehicle sales.")
    [p] = P.extract_promises("Acme", [t])
    assert (p.metric, p.target, p.deadline) == ("volume", "325000 units", "FY26")
    assert p.statement.startswith("For the whole year")  # original sentence kept


def test_rate_per_day_is_capacity():
    t = T("Q4FY24", "We will overall have about 3 million pens per day in terms of capacity.")
    [p] = P.extract_promises("Acme", [t])
    assert p.metric == "capacity"


# --- deadlines --------------------------------------------------------------------------


def test_add_quarters_does_not_skip_q4():
    assert P.add_quarters("Q3FY26", 1) == "Q4FY26"
    assert P.add_quarters("Q4FY26", 1) == "Q1FY27"
    assert P.add_quarters("Q2FY26", -3) == "Q3FY25"


def test_relative_and_month_deadlines():
    # the Q2 call is held in Q3: "next quarter" is Q4
    assert P.resolve_deadline("about 6,000 units next quarter", "Q2FY26") == "Q4FY26"
    assert P.resolve_deadline("by March we will be at 5.9 GWh", "Q2FY26") == "Q4FY26"
    assert P.resolve_deadline("operational at 6 GWh by September", "Q1FY27") == "Q2FY27"
    assert P.resolve_deadline("Q4 onwards a gross margin of 36%", "Q2FY26") == "Q4FY26"
    assert P.resolve_deadline("around 10% in the current financial year FY'26", "Q4FY25") == "FY26"
    assert P.resolve_deadline("achieving our FY26 sales growth range", "Q1FY26") == "FY26"


# --- presentation tables ----------------------------------------------------------------


def _deck(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=400)
    cols = [300, 380, 460, 540]
    rows = [
        (60, "Key Operating Metrics", ["Q1 FY26", "Q2 FY26", "Q3 FY26", "Q4 FY26"]),
        (80, "Deliveries (units)", ["68,192", "52,666", "", "20,256"]),
        (120, "Consolidated (in ₹cr)", ["Q1 FY26", "Q2 FY26", "Q3 FY26", "Q4 FY26"]),
        (140, "Revenue from Operations", ["828", "690", "470", "265"]),
        (160, "Gross Margin (%)", ["25.8%", "30.9%", "34.3%", "38.5%"]),
        (200, "Automotive Segment (in ₹cr)", ["Q1 FY26", "Q2 FY26", "Q3 FY26", "Q4 FY26"]),
        (220, "Gross Margin (%)", ["25.6%", "30.7%", "34.0%", "38.0%"]),
    ]
    for y, label, vals in rows:
        page.insert_text((40, y), label, fontsize=9)
        for x, v in zip(cols, vals, strict=True):
            if v:
                page.insert_text((x, y), v, fontsize=9)
    doc.save(path)
    return path


def test_parse_presentation_reads_consolidated_rows_by_column(tmp_path):
    pts = parse_presentation(_deck(tmp_path / "deck.pdf"))
    got = {(p.metric, p.period): p.value for p in pts}
    assert got[("deliveries", "Q1FY26")] == 68192
    assert ("deliveries", "Q3FY26") not in got  # blank cell stays blank
    assert got[("deliveries", "Q4FY26")] == 20256  # not shifted left into Q3
    assert got[("revenue", "Q4FY26")] == 265
    assert got[("gross margin", "Q4FY26")] == 38.5  # consolidated, not the segment's 38.0


def _pt(metric, period, value, unit="units", filed=dt.date(2026, 5, 20)):
    return KpiPoint(
        metric=metric, period=period, value=value, unit=unit, block="", page=1, filed=filed
    )


def test_agree_settles_fy_conflicts_by_quarter_sum_and_drops_the_rest():
    qs = [_pt("deliveries", f"Q{i}FY25", v) for i, v in enumerate([10, 20, 30, 40], 1)]
    fy = [_pt("deliveries", "FY25", 100), _pt("deliveries", "FY25", 90, filed=dt.date(2026, 8, 1))]
    other = [_pt("orders", "Q1FY26", 5), _pt("orders", "Q1FY26", 7)]
    out, conflicts = agree(qs + fy + other)
    assert out["deliveries/FY25"].value == 100
    assert "orders/Q1FY26" not in out and len(conflicts) == 1


def _kpis(*pts):
    out, _ = agree(list(pts))
    return PresentationKpis(points=out, filings=2, latest="2026-08-07")


def test_volume_promise_settled_by_presentation_deliveries():
    said = T("Q4FY25", "For Q1 FY26 we expect about 65,000 deliveries.")
    [p] = P.extract_promises("Acme", [said])
    kpis = _kpis(_pt("deliveries", "Q1FY26", 68192))
    r = P.check_promise(p, "Acme", [said], TODAY, None, kpis)
    assert r.status == PromiseStatus.KEPT and "68,192" in r.evidence
    assert any(c.doc_type.value == "investor_presentation" for c in r.citations)


def test_second_half_target_uses_q3_plus_q4():
    said = T("Q2FY26", "The guidance we will deliver for the second half is 100,000 units.")
    [p] = P.extract_promises("Acme", [said])
    kpis = _kpis(_pt("deliveries", "Q3FY26", 32680), _pt("deliveries", "Q4FY26", 20256))
    r = P.check_promise(p, "Acme", [said], TODAY, None, kpis)
    assert r.status == PromiseStatus.MISSED and "52,936" in r.evidence


def test_full_year_shortfall_is_a_miss_not_a_different_measure():
    said = T("Q1FY26", "For the whole year of FY26, we are targeting 3.25 lakh vehicle sales.")
    [p] = P.extract_promises("Acme", [said])
    kpis = _kpis(_pt("deliveries", "FY26", 173794))
    assert P.check_promise(p, "Acme", [said], TODAY, None, kpis).status == PromiseStatus.MISSED


def test_product_target_is_unverified_with_reason():
    said = T(
        "Q2FY26",
        "In Q4, which is when it launches, we should do about 7,000 units of the new model.",
    )
    later = T("Q4FY26", "Volumes for the launch were encouraging.")
    [p] = P.extract_promises("Acme", [said])
    kpis = _kpis(_pt("deliveries", "Q4FY26", 20256))
    r = P.check_promise(p, "Acme", [said, later], TODAY, None, kpis)
    assert r.status == PromiseStatus.UNVERIFIED
    assert "one product or segment" in r.evidence and "investor presentations" in r.evidence


def test_every_unverified_promise_names_sources_checked():
    said = T("Q4FY25", "We will spend capex of INR 150 crores for FY26.")
    later = T("Q4FY26", "Capex remains a focus for us.")
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, later], TODAY, None, _kpis())
    assert r.status == PromiseStatus.UNVERIFIED
    for source in ("official results", "investor presentations", "later calls"):
        assert source in r.evidence


def test_restated_guidance_without_time_frame_is_not_a_new_promise():
    first = T("Q4FY25", "We expect EBITDA margin of 16.5% to 17.5% in FY26.")
    again = T("Q2FY26", "Like I said, we will keep our EBITDA margin guidance of 16.5% to 17.5%.")
    [p] = P.extract_promises("Acme", [first, again])
    assert (p.quarter, p.deadline) == ("Q4FY25", "FY26")


def test_full_year_target_not_settled_by_one_quarter():
    said = T("Q3FY26", "We are confident of a gross margin of 50% plus for FY26.")
    q4 = T(
        "Q4FY26", "Gross profit for the quarter stood at INR95 crores with a gross margin of 67.6%."
    )
    [p] = P.extract_promises("Acme", [said])
    assert P.check_promise(p, "Acme", [said, q4], TODAY).status != PromiseStatus.KEPT
    assert P.quarter_only("EBITDA margin for Q4 FY'25 stood at 17.3%")
    assert not P.quarter_only("EBITDA margin for the full year stood at 17.3%")


def _qa(quarter, question, *answers):
    return Transcript(
        quarter=quarter,
        source_path="x",
        turns=[Turn(speaker="Analyst", role="analyst", text=question, page=4)]
        + [Turn(speaker="CEO", role="management", text=a, page=4) for a in answers],
    )


def test_product_guidance_answering_a_segment_question_is_scoped():
    t = _qa(
        "Q2FY26",
        "On BESS, what are the assumptions behind your revenue guidance?",
        "So, next quarter, when it launches, we should do about a ₹100 crore revenue, which "
        "means about 7,000-8,000 products sold. If you look at it, that is about 6,000-7,000 "
        "units next quarter, which we will deliver.",
    )
    ps = P.extract_promises("Acme", [t])
    assert {(p.metric, p.scope) for p in ps} == {("revenue", "BESS"), ("volume", "BESS")}
    kpis = _kpis(_pt("deliveries", "Q4FY26", 7500))
    vol = next(p for p in ps if p.metric == "volume")
    r = P.check_promise(vol, "Acme", [t, T("Q4FY26", "Volumes were good.")], TODAY, None, kpis)
    assert r.status == PromiseStatus.UNVERIFIED and "for BESS" in r.evidence


def test_company_guidance_is_not_scoped_by_a_segment_question():
    t = _qa(
        "Q4FY25",
        "How is the cell business doing?",
        "For Q1 FY26 we expect consolidated revenue of 800 crores.",
    )
    [p] = P.extract_promises("Acme", [t])
    assert p.scope is None
