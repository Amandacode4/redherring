import datetime as dt

import pymupdf

from redherring.analysis.scoring import credibility_score, prospectus_risk_score
from redherring.ipo_money import _calibrate, _match, spending_pattern
from redherring.models import ObjectUtilisation, PromiseStatus, RedFlag, Severity
from redherring.parsing.utilisation import (
    DeviationStatement,
    UtilisationRow,
    parse_deviation_statement,
)


def _place(path, rows):
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for row in rows:
        for x, text in row:
            page.insert_text((x, y), text, fontsize=8)
        y += 14
    doc.save(path)
    return path


def test_parse_deviation_statement(tmp_path):
    p = _place(
        tmp_path / "sod.pdf",
        [
            [(40, "Mode of Fund Raising Initial Public Offer")],
            [(40, "Report filed for Quarter ended December 31, 2024")],
            [(40, "Is there a Deviation / Variation in use of funds raised No")],
            [(40, "Amounts in INR million")],
            [(40, "Original Object"), (240, "Allocation"), (360, "Utilised")],
            [(40, "Part-financing the plant"), (240, "2,800.00"), (360, "725.24")],
            [(40, "General corporate purposes"), (240, "515.75"), (360, "511.26")],
            [(40, "Total"), (240, "3,315.75"), (360, "1,236.49")],
        ],
    )
    s = parse_deviation_statement(p)
    assert s.issue_type == "IPO" and s.deviation is False
    assert s.quarter_ended == dt.date(2024, 12, 31)
    assert [(r.allocation_cr, r.utilised_cr) for r in s.rows] == [(280.0, 72.524), (51.575, 51.126)]
    assert s.total_utilised_cr == 123.649


def test_calibrate_fixes_unit():
    st = DeviationStatement(
        source_path="x",
        issue_type="IPO",
        rows=[UtilisationRow(object="a", allocation_cr=122.764, utilised_cr=0, page=1)],
    )
    _calibrate(st, net_proceeds_cr=1227.64)
    assert st.rows[0].allocation_cr == 1227.64


def test_match_by_amount_then_words():
    rows = [
        UtilisationRow(object="(row 1)", allocation_cr=800.0, utilised_cr=65, page=1),
        UtilisationRow(object="Funding working capital", allocation_cr=1.0, page=1),
    ]
    assert _match("Repayment of borrowings", 800.0, rows) is rows[0]
    assert _match("Funding working capital gap", 135.0, rows) is rows[1]


def test_spending_pattern():
    objs = [
        ObjectUtilisation(object="Capex", planned_cr=1000, utilised_cr=50),
        ObjectUtilisation(object="General corporate purposes", planned_cr=100, utilised_cr=60),
    ]
    [note] = spending_pattern(objs)
    assert "60%" in note and "5%" in note
    objs[1].utilised_cr = 5
    assert spending_pattern(objs) == []


def test_scores():
    flags = [
        RedFlag(id="a", title="t", severity=Severity.HIGH, finding="f"),
        RedFlag(id="b", title="t", severity=Severity.MEDIUM, finding="f"),
    ]
    assert prospectus_risk_score(flags) == 37.0
    assert prospectus_risk_score(flags * 5) == 100.0
    assert credibility_score({PromiseStatus.KEPT: 3}) is None
    assert (
        credibility_score(
            {PromiseStatus.KEPT: 4, PromiseStatus.MISSED: 1, PromiseStatus.PENDING: 9}
        )
        == 80.0
    )
