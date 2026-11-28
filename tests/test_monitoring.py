"""Monitoring agency reports and the IPO money trail (Fix 1)."""

import datetime as dt
from pathlib import Path

import pymupdf

from redherring.ipo_money import calibrate_report, plan_changes
from redherring.models import ObjectUtilisation
from redherring.parsing.monitoring import parse_monitoring_report

FIX = Path(__file__).parent / "fixtures" / "monitoring"


def test_real_ola_report_splits_ipo_and_qip():
    """Ola's Sep 2026 filing holds two reports (ICRA for the IPO, CRISIL for the QIP)."""
    reps = parse_monitoring_report(FIX / "ola_ipo_qip_2026-09-30.pdf")
    by_type = {r.issue_type: r for r in reps}
    assert set(by_type) == {"IPO", "QIP"}
    ipo = by_type["IPO"]
    assert ipo.quarter_ended == dt.date(2026, 9, 30)
    rows = {x.sn: x for x in ipo.rows if x.sn}
    assert rows[1].proposed_cr == 0.0  # cell-plant capex cut to nil after the IPO
    assert (rows[2].proposed_cr, rows[2].utilised_cr) == (800.0, 800.0)
    assert (rows[3].proposed_cr, rows[3].utilised_cr) == (930.0, 927.039)
    assert rows[6].proposed_cr == 870.0  # object added after the IPO
    assert round(sum(x.proposed_cr for x in rows.values()), 2) == 5275.06  # = net proceeds
    assert all(x.proposed_cr < 400 for x in by_type["QIP"].rows)  # QIP money kept apart


def _pdf(path, pages):
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        y = 60
        for line in text.splitlines():
            page.insert_text((40, y), line, fontsize=8)
            y += 12
    doc.save(path)
    return path


def test_four_value_rows_and_serial_on_line_above(tmp_path):
    """Some reports print 'proposed' on separate lines: derive it as end + unutilised.
    Some print the serial number on the line above the values."""
    text = (
        "Type of Issue: Initial Public Offer\nFor quarter ended: December 31, 2025\n"
        "(ii) Progress in the object(s)  [Rs. Crore]\n"
        "1    proceeds\nof certain indebtedness   50.00   50.00   -   50.00   Nil   No comments\n"
        "2   Same as above   616.435   123.808   740.243   764.757   No comments\n"
        "Total   5500.000   3193.366   800.502   3993.868   1506.132\n"
        "5. Details of utilization of proceeds stated as General Corporate Purpose"
    )
    [rep] = parse_monitoring_report(_pdf(tmp_path / "m.pdf", [text]))
    rows = {x.sn: x for x in rep.rows}
    assert (rows[1].proposed_cr, rows[1].utilised_cr) == (50.0, 50.0)
    assert rows[2].proposed_cr == 1505.0 and rows[2].utilised_cr == 740.243
    assert len(rep.rows) == 2  # the Total row is not an object


def test_calibrate_million_report_to_crore(tmp_path):
    text = (
        "Type of Issue: Initial Public Offer\nFor quarter ended: June 30, 2026\n"
        "(ii) Progress in the object(s)\n"
        "1 cost of establishing   2,800.00   2,763.54   36.46   2,800.00   -\n"
        "2 General Corporate   527.24   527.24   -   527.24   -\n"
    )
    [rep] = parse_monitoring_report(_pdf(tmp_path / "d.pdf", [text]))
    assert calibrate_report(rep, 331.575, [280.0, 51.575])
    assert [x.proposed_cr for x in rep.rows] == [280.0, 52.724]


def test_plan_changes_flags_material_reallocations_only():
    objs = [
        ObjectUtilisation(
            object="Capex", planned_cr=1227.64, revised_cr=0.0, deviation_cr=-1227.64
        ),
        ObjectUtilisation(
            object="General corporate purposes",
            planned_cr=51.58,
            revised_cr=52.72,
            deviation_cr=1.14,
        ),
        ObjectUtilisation(object="Added after the IPO: debt repayment", revised_cr=870.0),
    ]
    [note] = plan_changes(objs)
    assert "Capex" in note and "₹1,227.6 → ₹0.0 cr" in note and "debt repayment" in note
    assert "General corporate" not in note  # routine top-up
