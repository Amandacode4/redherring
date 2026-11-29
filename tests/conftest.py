from pathlib import Path

import pymupdf
import pytest


def make_pdf(path: Path, pages: list[str]) -> Path:
    """Write a simple text PDF, one string per page (lines separated by newlines)."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        y = 72
        for line in text.splitlines():
            page.insert_text((72, y), line, fontsize=10)
            y += 14
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def mini_drhp(tmp_path: Path) -> Path:
    toc = "\n".join(
        [
            "TABLE OF CONTENTS",
            "RISK FACTORS ........ 3",
            "OBJECTS OF THE OFFER ........ 4",
            "OUR BUSINESS ........ 5",
            "FINANCIAL INFORMATION ........ 6",
            "OUTSTANDING LITIGATION AND MATERIAL DEVELOPMENTS ........ 7",
        ]
    )
    pages = [
        "Draft Red Herring Prospectus\nAcme Widgets Limited\nObjects of the Offer\nRisk Factors",
        toc,
        "SECTION II: RISK FACTORS\nWe depend on a few customers.\n"
        "Our top 5 customers are 62% of revenue.\n1",
        "OBJECTS OF THE OFFER\nRepayment of borrowings: 150.00 crore\n2",
        "OUR BUSINESS\nWe make widgets. The risk factors above matter.\n3",
        "FINANCIAL INFORMATION\nRestated profit after tax 45.2\n4",
        "More financial tables\n5",
        "OUTSTANDING LITIGATION AND MATERIAL DEVELOPMENTS\nThere are 12 pending cases.\n6",
    ]
    return make_pdf(tmp_path / "mini_drhp.pdf", pages)


@pytest.fixture(autouse=True)
def _offline(monkeypatch, request):
    """Tests never touch the network (sources fall back to cache/snapshot), except tests
    that build their own mock transport."""
    if "mock_http" not in request.keywords:
        monkeypatch.setenv("REDHERRING_OFFLINE", "1")
