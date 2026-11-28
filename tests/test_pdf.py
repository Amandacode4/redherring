import pytest

from redherring.parsing.pdf import extract_pages, is_toc_page, split_sections
from redherring.parsing.sections import locate_drhp_sections, missing_sections


def test_extract_pages_keeps_page_map(mini_drhp):
    pdf = extract_pages(mini_drhp)
    assert pdf.page_count == 8
    assert "top 5 customers" in pdf.page(3).text
    assert pdf.page(3).label == "1"  # printed page number differs from PDF index
    assert pdf.empty_pages == []


def test_search_returns_page_and_line(mini_drhp):
    hits = extract_pages(mini_drhp).search(r"pending cases")
    assert hits == [(8, "There are 12 pending cases.")]


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_pages(tmp_path / "nope.pdf")


def test_toc_page_detected(mini_drhp):
    pdf = extract_pages(mini_drhp)
    assert is_toc_page(pdf.page(2))
    assert not is_toc_page(pdf.page(3))


def test_drhp_sections_skip_toc_and_set_ranges(mini_drhp):
    secs = locate_drhp_sections(extract_pages(mini_drhp))
    assert secs["risk_factors"].start_page == 3  # "SECTION II:" prefix allowed
    assert secs["risk_factors"].end_page == 3
    assert secs["objects_of_issue"].start_page == 4
    assert secs["financial_information"].start_page == 6
    assert secs["financial_information"].end_page == 7
    assert secs["litigation"].end_page == 8
    # "risk factors" mentioned mid-sentence on the business page must not start a section
    assert secs["our_business"].start_page == 5
    assert "mdna" in missing_sections(secs)


def test_split_sections_generic(mini_drhp):
    secs = split_sections(extract_pages(mini_drhp), {"biz": [r"OUR BUSINESS"]})
    assert secs["biz"].start_page == 5 and secs["biz"].end_page == 8
