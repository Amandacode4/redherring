"""OCR fallback for scanned pages (skipped where Tesseract isn't installed)."""

import pymupdf
import pytest

from redherring.parsing.pdf import extract_pages, tessdata_dir

pytestmark = pytest.mark.skipif(tessdata_dir() is None, reason="Tesseract not installed")


def test_scanned_page_is_ocrd(tmp_path):
    # Render a text page to an image and put only the image in a new PDF: a "scan".
    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((72, 100), "Revenue from operations 455 265 828", fontsize=16)
    pix = page.get_pixmap(dpi=200)
    scan = pymupdf.open()
    sp = scan.new_page(width=page.rect.width, height=page.rect.height)
    sp.insert_image(sp.rect, pixmap=pix)
    path = tmp_path / "scan.pdf"
    scan.save(path)
    pdf = extract_pages(path)
    assert pdf.ocr_pages == [1] and pdf.empty_pages == []
    assert "Revenue from operations" in pdf.page(1).text and "828" in pdf.page(1).text
