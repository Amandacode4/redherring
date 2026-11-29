"""Official results parsing and its use in promise checks."""

import datetime as dt

import pymupdf

from redherring.analysis import promises as P
from redherring.models import PromiseStatus
from redherring.official import OfficialRevenue
from redherring.parsing.results import ResultPoint, consolidate, parse_results
from redherring.parsing.transcript import Transcript, Turn


def _place(path, rows):
    doc = pymupdf.open()
    page = doc.new_page(width=700)
    y = 60
    for row in rows:
        for x, text in row:
            page.insert_text((x, y), text, fontsize=7)
        y += 12
    doc.save(path)
    return path


def test_split_header_and_year_to_date_columns(tmp_path):
    """DOMS layout: month names on one line, '30,2026' on the next; quarter columns first,
    then six-month year-to-date (skipped), then the previous fiscal year."""
    p = _place(tmp_path / "r.pdf", [
        [(40, "Statement of Unaudited Consolidated Financial Results (in lakhs)")],
        [(300, "Quarter ended"), (450, "Six months ended"), (560, "Year ended")],
        [(300, "September"), (350, "June"), (400, "September"), (450, "September"),
         (500, "September"), (560, "March")],
        [(300, "30,2026"), (350, "30,2026"), (400, "30,2025"), (450, "30,2026"),
         (500, "30,2025"), (560, "31,2026")],
        [(40, "Revenue from operations"), (300, "66,775.40"), (350, "67,050.82"),
         (400, "56,791.06"), (450, "133,826.22"), (500, "113,018.78"), (560, "232,636.52")],
    ])  # fmt: skip
    pts = {(x.period_end, x.months): x.revenue_raw for x in parse_results(p)}
    assert pts == {
        (dt.date(2026, 9, 30), 3): 66775.40,
        (dt.date(2026, 6, 30), 3): 67050.82,
        (dt.date(2025, 9, 30), 3): 56791.06,
        (dt.date(2026, 3, 31), 12): 232636.52,
    }


def test_ocr_thousands_dot_and_bad_rows(tmp_path):
    good = _place(tmp_path / "g.pdf", [
        [(40, "Consolidated financial results (INR in crores)")],
        [(300, "June"), (350, "March"), (400, "June"), (450, "March")],
        [(300, "30, 2026"), (350, "31, 2026"), (400, "30, 2025"), (450, "31, 2026")],
        [(300, "Quarter"), (450, "Year ended")],
        [(40, "I. Revenue from operations"), (300, "455"), (350, "265"), (400, "828"),
         (450, "2.253")],
    ])  # fmt: skip
    pts = {(x.period_end, x.months): x.revenue_raw for x in parse_results(good)}
    assert pts[(dt.date(2026, 3, 31), 12)] == 2253  # "2.253" in an integer table = 2,253
    assert pts[(dt.date(2026, 6, 30), 3)] == 455


def test_consolidate_drops_disagreeing_copies():
    a = ResultPoint(
        period_end=dt.date(2024, 9, 30), months=3, revenue_raw=1214, page=1, current_column=True
    )
    b = a.model_copy(update={"revenue_raw": 1.214, "current_column": False})
    c = a.model_copy(update={"period_end": dt.date(2024, 6, 30), "revenue_raw": 1644})
    out = consolidate([a, b, c])
    assert (dt.date(2024, 9, 30), 3) not in out and (dt.date(2024, 6, 30), 3) in out


def _official(points):
    pts = {OfficialRevenue.key(e, m): ResultPoint(period_end=e, months=m, revenue_raw=v,
                                                  page=6, current_column=True)
           for (e, m), v in points.items()}  # fmt: skip
    return OfficialRevenue(points=pts, unit_to_crore=1.0)


def _t(q, *lines):
    return Transcript(
        quarter=q,
        source_path="x",
        turns=[Turn(speaker="CFO", role="management", text=s, page=2) for s in lines],
    )


def test_official_results_settle_company_revenue_promises():
    said = _t("Q4FY26", "Looking ahead to Q1 FY27, we expect consolidated revenue of 500 crores.")
    [p] = P.extract_promises("Acme", [said])
    off = _official({(dt.date(2026, 6, 30), 3): 455.0})
    r = P.check_promise(p, "Acme", [said], dt.date(2026, 11, 29), off)
    assert r.status == PromiseStatus.MISSED and r.actual == "₹455 cr"
    assert any("Quarterly results" in c.source_doc for c in r.citations)


def test_official_growth_and_segment_targets():
    said = _t(
        "Q4FY25",
        "We expect the company's growth in revenues to be around 18% for FY26.",
        "We expect service revenue of 40 crores in Q1 FY26.",
    )
    promises = {p.metric: p for p in P.extract_promises("Acme", [said])}
    off = _official({(dt.date(2026, 3, 31), 12): 2326.0, (dt.date(2025, 3, 31), 12): 1913.0,
                     (dt.date(2025, 6, 30), 3): 828.0})  # fmt: skip
    g = P.check_promise(promises["revenue growth"], "Acme", [said], dt.date(2026, 11, 29), off)
    assert g.status == PromiseStatus.KEPT and g.actual == "21.6%"
    seg = P.check_promise(promises["revenue"], "Acme", [said], dt.date(2026, 11, 29), off)
    assert "official" not in seg.evidence  # a segment target isn't judged on company revenue


def test_full_year_target_not_settled_mid_year():
    said = _t("Q4FY26", "We expect revenue growth of 18% for FY27.")
    q1 = _t("Q1FY27", "Operating revenues for the quarter grew by 19.2% to INR670 crores.")
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, q1], dt.date(2026, 11, 29))
    assert r.status == PromiseStatus.PENDING and "on track" in r.evidence


def test_ocr_retry_only_for_garbled_text(tmp_path):
    import pymupdf

    from redherring.parsing.results import text_layer_unreadable

    def pdf(text):
        p = tmp_path / f"{abs(hash(text))}.pdf"
        d = pymupdf.open()
        page = d.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 800), text, fontsize=9)
        d.save(p)
        return p

    clean = "The Board of Directors of the Company approved the results for the quarter. " * 8
    garbled = "td.rfor8.t.ci.coE Tct photrG Unruditcd Sbndrlonc Flpos.s Strtem rr0t Td.pLon " * 8
    assert not text_layer_unreadable(pdf(clean))
    assert text_layer_unreadable(pdf(garbled))
