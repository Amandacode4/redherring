from pathlib import Path

import pytest

from redherring import lookup
from redherring.models import DocType, ResponseStatus
from redherring.sources import exchange, sebi
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable

FIX = Path(__file__).parent / "fixtures"


def _blocked(*_a, **_k):
    raise SourceUnavailable("blocked in test")


@pytest.fixture
def offline(monkeypatch, tmp_path):
    """No network: NSE list from fixture, SEBI + NSE announcements blocked."""
    companies = exchange.parse_equity_list((FIX / "nse/EQUITY_L_head.csv").read_text())
    monkeypatch.setattr(exchange, "load_equity_list", lambda cache=None: (companies, None))
    monkeypatch.setattr(sebi, "search_filings", _blocked)
    monkeypatch.setattr(exchange, "fetch_nse_announcements", _blocked)
    return Cache(tmp_path)


@pytest.mark.parametrize("query", ["DOMS", "doms industries", "DOMS Industries Limited"])
def test_demo_company_offline_uses_manifest(offline, query):
    r = lookup.find_company(query, cache=offline)
    assert r.company.nse_symbol == "DOMS"
    assert r.status == ResponseStatus.PARTIAL
    types = {d.doc_type for d in r.documents}
    assert {DocType.DRHP, DocType.RHP, DocType.PROSPECTUS} <= types
    assert any("demo snapshot" in n for n in r.notes)


def test_all_demo_manifests_resolve(offline):
    for sym in ["OLAELEC", "HYUNDAI", "IDEAFORGE", "DOMS"]:
        r = lookup.find_company(sym, cache=offline)
        assert r.company.nse_symbol == sym
        assert any(d.doc_type == DocType.RHP for d in r.documents), sym


def test_non_demo_company_resolves_without_documents(offline):
    r = lookup.find_company("Swiggy", cache=offline)
    assert r.company.nse_symbol == "SWIGGY"
    assert r.documents == []
    assert any("local prospectus PDF" in n for n in r.notes)


def test_unknown_company(offline):
    r = lookup.find_company("zzqqxx", cache=offline)
    assert r.status == ResponseStatus.NOT_FOUND and r.company is None


def test_live_sebi_result_is_cached(offline, monkeypatch):
    calls = []
    filing = sebi.SebiFiling(
        title="Swiggy Limited - RHP", date="2024-10-28",
        detail_url="https://www.sebi.gov.in/x.html", doc_type=DocType.RHP,
    )  # fmt: skip
    monkeypatch.setattr(sebi, "search_filings", lambda q: calls.append(q) or [filing])
    for _ in range(2):
        r = lookup.find_company("SWIGGY", cache=offline)
    assert [d.title for d in r.documents] == ["Swiggy Limited - RHP"]
    assert calls == ["Swiggy"]  # second call served from cache


@pytest.mark.parametrize(
    "name,title,ok",
    [
        ("Sai Silks (Kalamandir) Limited", "Sai Silks (Kalamandi) Limited – Prospectus", True),
        ("Ecos (India) Mobility & Hospitality Limited",
         "ECOS India Mobility and Hospitality Limited - RHP", True),
        ("Ola Electric Mobility Limited", "Olatech Solutions Limited - DRHP", False),
        ("Tata Technologies Limited", "Tata Motors Limited - Prospectus", False),
    ],
)  # fmt: skip
def test_title_matches(name, title, ok):
    assert lookup.title_matches(name, title) is ok


def test_choose_document_ignores_old_ipo_attempts():
    import datetime as dt

    from redherring.models import Document
    from redherring.prospectus import choose_document

    docs = [
        Document(doc_type=DocType.RHP, title="X Limited", date=dt.date(2013, 2, 7)),
        Document(doc_type=DocType.DRHP, title="X Limited - DRHP", date=dt.date(2023, 7, 1)),
    ]
    assert choose_document(docs, dt.date(2023, 9, 27)).date == dt.date(2023, 7, 1)
    assert choose_document(docs[:1], dt.date(2023, 9, 27)) is None


def test_title_matches_reversed_order():
    assert lookup.title_matches(
        "Bajaj Housing Finance Limited", "Prospectus - Bajaj Housing Finance Limited"
    )
