import pymupdf
import pytest

from redherring.parsing import tables as T


@pytest.mark.parametrize(
    "tok,val",
    [
        ("1,234.50", 1234.5),
        ("(60.26)", -60.26),
        ("-", 0.0),
        ("Nil", 0.0),
        ("7,617.98*", 7617.98),
        ("12,30,000.00", 1230000.0),
    ],
)
def test_parse_number(tok, val):
    assert T.parse_number(tok) == val


@pytest.mark.parametrize(
    "tok,ok",
    [
        ("2023", False),
        ("31", False),
        ("1,860.07", True),
        ("(146.26)", True),
        ("-", True),
        ("abc", False),
    ],
)
def test_is_value_token(tok, ok):
    assert T.is_value_token(tok) is ok


def _table_pdf(path, rows):
    """rows: list of lists of (x, text) placed on successive lines."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for row in rows:
        for x, text in row:
            page.insert_text((x, y), text, fontsize=8)
        y += 12
    doc.save(path)
    return str(path)


def test_newest_first_with_stub_period(tmp_path):
    p = _table_pdf(
        tmp_path / "t.pdf",
        [
            [(40, "Statement of profit and loss (INR in million)")],
            [(230, "Three"), (330, "Year"), (430, "Year")],
            [(230, "months"), (330, "ended"), (430, "ended")],
            [(230, "June 30, 2024"), (330, "March 31, 2024"), (430, "March 31, 2023")],
            [
                (40, "Revenue from operations"),
                (240, "1,000.00"),
                (340, "3,500.50"),
                (440, "(20.00)"),
            ],
        ],
    )
    s = T.read_series(p, [1], __import__("re").compile(r"(?i)^revenue"), "revenue")
    assert [x.label for x in s.periods] == ["3M to 2024-06-30", "FY2024", "FY2023"]
    assert s.values == {"3M to 2024-06-30": 100.0, "FY2024": 350.05, "FY2023": -2.0}  # crore


def test_split_year_header_and_verb_may(tmp_path):
    p = _table_pdf(
        tmp_path / "t.pdf",
        [
            [(40, "Amounts may differ due to rounding (Amount in INR Millions)")],
            [(40, "Particulars"), (240, "2022-23"), (330, "2021-22")],
            [(40, "Net cash from operating activities"), (240, "(532.30)"), (330, "665.20")],
        ],
    )
    s = T.read_series(p, [1], __import__("re").compile(r"(?i)^net cash"), "cfo")
    assert [x.label for x in s.periods] == ["FY2023", "FY2022"]
    assert s.values["FY2023"] == -53.23


def test_unresolvable_header_returns_none(tmp_path):
    p = _table_pdf(
        tmp_path / "t.pdf",
        [
            [(40, "(INR in million)")],
            [(40, "Revenue from operations"), (240, "1,000.00"), (340, "900.00")],
        ],
    )
    assert T.read_series(p, [1], __import__("re").compile(r"(?i)^revenue"), "r") is None
