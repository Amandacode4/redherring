import datetime as dt
from pathlib import Path

import pytest

from redherring.models import Company, DocType
from redherring.sources import cache as cache_mod
from redherring.sources import exchange, sebi
from redherring.sources.cache import Cache, Origin, slugify, user_file
from redherring.sources.http import SourceUnavailable

FIX = Path(__file__).parent / "fixtures"


# --- cache ----------------------------------------------------------------------------


def test_slugify():
    assert slugify("Swiggy Limited") == "swiggy"
    assert slugify("FSN E-Commerce Ventures Ltd.") == "fsn-e-commerce-ventures"


def test_cache_downloads_then_reuses(tmp_path):
    c = Cache(tmp_path)
    calls = []
    first = c.fetch("Acme", "rhp", "a.pdf", lambda: calls.append(1) or b"%PDF-1", url="u")
    again = c.fetch("Acme", "rhp", "a.pdf", lambda: calls.append(1) or b"%PDF-2")
    assert first.origin == Origin.NETWORK and again.origin == Origin.CACHE
    assert again.path.read_bytes() == b"%PDF-1" and again.url == "u" and len(calls) == 1


def test_cache_falls_back_to_stale_copy_with_note(tmp_path):
    c = Cache(tmp_path)
    c.put("Acme", "master", "x.csv", b"old")

    def boom():
        raise SourceUnavailable("blocked")

    got = c.fetch("Acme", "master", "x.csv", boom, max_age=dt.timedelta(seconds=0))
    assert got.origin == Origin.CACHE and got.path.read_bytes() == b"old"
    assert "blocked" in got.note and "cached copy" in got.note


def test_cache_raises_when_nothing_cached(tmp_path):
    def boom():
        raise SourceUnavailable("blocked")

    with pytest.raises(SourceUnavailable):
        Cache(tmp_path).fetch("Acme", "rhp", "a.pdf", boom)


def test_user_file(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF")
    assert user_file(str(p)).origin == Origin.USER_FILE
    with pytest.raises(FileNotFoundError):
        user_file(str(tmp_path / "missing.pdf"))


# --- sebi -----------------------------------------------------------------------------


def test_parse_sebi_search_results():
    body = (FIX / "sebi/search_swiggy_rhp.html").read_text()
    rows = sebi.parse_search_results(body, DocType.RHP)
    assert [r.title for r in rows] == ["Swiggy Limited - Addendum to RHP", "Swiggy Limited - RHP"]
    assert rows[1].date == dt.date(2024, 10, 28)
    assert rows[1].doc_type == DocType.RHP and not rows[1].is_addendum
    assert rows[0].is_addendum
    assert rows[1].detail_url.endswith("swiggy-limited-rhp_88045.html")


def test_parse_sebi_pdf_url_from_iframe():
    url = "https://www.sebi.gov.in/filings/public-issues/nov-2026/x_97166.html"
    got = sebi.parse_pdf_url((FIX / "sebi/detail_nlc_drhp.html").read_text(), url)
    assert got == "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1795590337595.pdf"


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Acme Limited - DRHP", (DocType.DRHP, False)),
        ("Acme Limited - UDRHP-1", (DocType.DRHP, False)),
        ("Acme Limited - Addendum to the DRHP", (DocType.DRHP, True)),
        ("Acme Limited - RHP", (DocType.RHP, False)),
        ("Acme Limited - Prospectus", (DocType.PROSPECTUS, False)),
        ("Acme Limited - Corigendum to RHP", (DocType.RHP, True)),
    ],
)
def test_classify_title(title, expected):
    assert sebi.classify_title(title, DocType.DRHP) == expected


# --- exchange -------------------------------------------------------------------------


@pytest.fixture
def companies():
    return exchange.parse_equity_list((FIX / "nse/EQUITY_L_head.csv").read_text())


def test_parse_equity_list(companies):
    swiggy = next(c for c in companies if c.nse_symbol == "SWIGGY")
    assert swiggy.name == "Swiggy Limited"
    assert swiggy.isin == "INE00H001014"
    assert swiggy.listing_date == dt.date(2024, 11, 13)


@pytest.mark.parametrize(
    "query,symbol",
    [("SWIGGY", "SWIGGY"), ("swiggy", "SWIGGY"), ("Swiggy Ltd", "SWIGGY"),
     ("FSN E-Commerce", "NYKAA"), ("INE0V6F01027", "HYUNDAI"), ("ideaforge", "IDEAFORGE")],
)  # fmt: skip
def test_match_companies(companies, query, symbol):
    assert exchange.match_companies(query, companies)[0].nse_symbol == symbol


def test_match_companies_no_match(companies):
    assert exchange.match_companies("zzqqxx", companies) == []


@pytest.mark.parametrize(
    "desc,text,doc_type",
    [
        ("Analysts/Institutional Investor Meet/Con. Call Updates",
         "X Limited has informed the Exchange about Transcript", DocType.CONCALL_TRANSCRIPT),
        ("Analysts/Institutional Investor Meet/Con. Call Updates",
         "X has informed the Exchange about schedule of Earnings Conference Call-Q2", None),
        ("Analysts/Institutional Investor Meet/Con. Call Updates",
         "X has informed the Exchange about Audio Recording", None),
        ("Investor Presentation", "X has informed the Exchange about Investor Presentation",
         DocType.INVESTOR_PRESENTATION),
        ("Updates", "X regarding 'Company announcement on pledge of shares by Promoter'.",
         DocType.PLEDGE_DISCLOSURE),
        ("Disclosure under SEBI Takeover Regulations", "Regulation 31(4) of the SEBI (SAST)",
         DocType.INSIDER_DISCLOSURE),
        ("Monitoring Agency Report", "Monitoring Agency Report for quarter ended Sep 2025",
         DocType.MONITORING_AGENCY_REPORT),
        ("Statement of deviation(s) or variation(s) under Reg. 32", "",
         DocType.DEVIATION_STATEMENT),
        ("Outcome of Board Meeting", "X has submitted the unaudited financial results",
         DocType.QUARTERLY_RESULTS),
        ("Copy of Newspaper Publication", "Newspaper ads for the Financial Results", None),
        ("Resignation", "Change in Directors", None),
    ],
)  # fmt: skip
def test_classify_announcement(desc, text, doc_type):
    assert exchange.classify_announcement(desc, text) == doc_type


def test_parse_real_nse_announcements():
    import json

    rows = json.loads((FIX / "nse/announcements_ideaforge.json").read_text())
    docs = exchange.parse_nse_announcements(rows)
    transcripts = [d for d in docs if d.doc_type == DocType.CONCALL_TRANSCRIPT]
    assert len(transcripts) == 3
    assert all(d.url.endswith(".pdf") for d in transcripts)
    assert transcripts[0].title == "Transcript"
    assert docs == sorted(docs, key=lambda d: d.date, reverse=True)
    assert not any("schedule" in d.title.lower() for d in docs)


def test_list_exchange_documents_falls_back_to_manifest(tmp_path, monkeypatch):
    demo = tmp_path / "acme"
    demo.mkdir()
    (demo / "manifest.json").write_text(
        '{"company": {"name": "Acme Limited", "nse_symbol": "ACME"},'
        ' "documents": [{"doc_type": "concall_transcript", "title": "Q1FY26 call"},'
        '               {"doc_type": "rhp", "title": "RHP"}]}'
    )
    monkeypatch.setattr(cache_mod, "DEMO_DIR", tmp_path)
    monkeypatch.setattr(
        exchange, "load_demo_manifests", lambda: cache_mod.load_demo_manifests(tmp_path)
    )

    def blocked(symbol, cache=None):
        raise SourceUnavailable("Akamai 403")

    monkeypatch.setattr(exchange, "fetch_nse_announcements", blocked)
    docs, notes = exchange.list_exchange_documents(Company(name="Acme Limited", nse_symbol="ACME"))
    assert [d.title for d in docs] == ["Q1FY26 call"]  # SEBI docs excluded
    assert any("Akamai" in n for n in notes) and any("demo" in n for n in notes)


def test_seed_snapshot_used_when_source_blocked(tmp_path, monkeypatch):
    seed = tmp_path / "seed"
    c = Cache(tmp_path / "cache")
    c.seed = seed
    Cache(seed, seed=None).put("Acme", "nse_announcements", "a.json", b"[]")

    def blocked():
        raise SourceUnavailable("HTTP 403")

    got = c.fetch("Acme", "nse_announcements", "a.json", blocked, max_age=dt.timedelta(days=1))
    assert got.origin == Origin.DEMO and "bundled snapshot" in got.note
    live = c.fetch("Acme", "nse_announcements", "a.json", lambda: b"[1]",
                   max_age=dt.timedelta(days=1))  # fmt: skip
    assert live.origin == Origin.NETWORK  # a reachable source wins over the snapshot


@pytest.mark.mock_http
def test_blocked_host_fails_fast_after_first_refusal(monkeypatch):
    import httpx

    from redherring.sources import http

    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(403)

    monkeypatch.setattr(http, "MIN_INTERVAL_S", 0)
    monkeypatch.setattr(http, "_down_until", {})
    monkeypatch.setattr(http, "_refusals", {})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    for _ in range(5):
        with pytest.raises(http.SourceUnavailable):
            http.request(client, "GET", "https://blocked.example/x")
    assert len(calls) == http.TRIP_AFTER  # after 3 refusals, no more network calls


def test_sebi_relative_pdf_link_is_made_absolute():
    from redherring.sources.sebi import parse_pdf_url

    html = "<iframe src='../../../web/?file=/sebi_data/attachdocs/oct-2021/1635403630778.PDF'>"
    url = parse_pdf_url(html, "https://www.sebi.gov.in/filings/public-issues/oct-2021/x.html")
    assert url == "https://www.sebi.gov.in/sebi_data/attachdocs/oct-2021/1635403630778.PDF"


@pytest.mark.mock_http
def test_remote_store_round_trip(monkeypatch, tmp_path):
    import httpx

    from redherring.sources import cache as cache_mod
    from redherring.sources import remote_store

    stored: dict[str, bytes] = {}

    def handler(req):
        key = req.url.path.split("/storage/v1/object/redherring-cache/")[1]
        assert req.headers["apikey"] == "k"
        if req.method == "POST":
            stored[key] = req.content
            return httpx.Response(200)
        return httpx.Response(200, content=stored[key]) if key in stored else httpx.Response(404)

    real = httpx.Client

    def fake_client(**kw):
        return real(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(remote_store.httpx, "Client", fake_client)
    monkeypatch.setenv("REDHERRING_STORE_URL", "https://x.supabase.co")
    monkeypatch.setenv("REDHERRING_STORE_KEY", "k")
    monkeypatch.setattr(cache_mod, "CACHE_DIR", tmp_path / "a")
    c = cache_mod.Cache(root=tmp_path / "a", seed=tmp_path / "seed")
    c.put("Acme Ltd", "parsed", "x.json", b'{"ok": 1}')
    c.put("Acme Ltd", "prospectus", "big.pdf", b"%PDF")  # raw downloads never leave the disk
    assert set(stored) == {"acme/parsed/x.json"}
    # a fresh instance (empty disk) gets the parsed result back from the store
    monkeypatch.setattr(cache_mod, "CACHE_DIR", tmp_path / "b")
    fresh = cache_mod.Cache(root=tmp_path / "b", seed=tmp_path / "seed")
    assert fresh.get("Acme Ltd", "parsed", "x.json").path.read_bytes() == b'{"ok": 1}'
