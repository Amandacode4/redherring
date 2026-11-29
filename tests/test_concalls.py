import datetime as dt
from pathlib import Path

import pymupdf
import pytest

from redherring.analysis import promises as P
from redherring.analysis.say_vs_do import (
    ShareholdingPoint,
    announcement_actions,
    find_contradictions,
    stake_actions,
)
from redherring.analysis.tone import hedge_score, trend_summary
from redherring.models import Citation, DocType, Document, PromiseStatus, QuarterTone, Severity
from redherring.parsing.transcript import (
    Transcript,
    Turn,
    fiscal_quarter,
    parse_transcript,
    quarter_end,
)


def _pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        y = 60
        for line in text.splitlines():
            page.insert_text((50, y), line, fontsize=9)
            y += 13
    doc.save(path)
    return path


@pytest.fixture
def call_pdf(tmp_path):
    cover = (
        "Subject: Transcript of Earnings Conference Call held on November 12, 2026\n"
        "for the quarter ended September 30, 2026"
    )
    title = (
        "Acme Limited\nQ2 FY27 Earnings Conference Call\nNovember 12, 2026\nManagement:\n"
        "Mr. Ravi Kumar - Managing Director\nMs. Asha Rao - Chief Financial Officer\n"
        "Page 1 of 3"
    )
    body = (
        "Moderator: Good day and welcome to the call.\n"
        "Ravi Kumar: We expect revenue growth of 20% to 25% in FY28.\n"
        "It has been a challenging quarter with headwinds.\n"
        "John Analyst: Thanks. What about margins?\n"
        "Asha Rao: EBITDA margin was 14% for the quarter.\n"
    )
    return _pdf(tmp_path / "call.pdf", [cover, title, body])


def test_parse_transcript(call_pdf):
    t = parse_transcript(call_pdf, url="u")
    assert t.quarter == "Q2FY27" and t.call_date == dt.date(2026, 11, 12)
    assert t.management == ["Ravi Kumar", "Asha Rao"]
    roles = {x.speaker: x.role for x in t.turns}
    assert roles == {
        "Moderator": "moderator",
        "Ravi Kumar": "management",
        "John Analyst": "analyst",
        "Asha Rao": "management",
    }
    assert "headwinds" in t.turns[1].text  # continuation line appended


@pytest.mark.parametrize(
    "d,q",
    [
        (dt.date(2026, 4, 1), "Q1FY27"),
        (dt.date(2026, 12, 31), "Q3FY27"),
        (dt.date(2027, 3, 31), "Q4FY27"),
    ],
)
def test_fiscal_quarter(d, q):
    assert fiscal_quarter(d) == q
    assert quarter_end(q) >= d


def T(quarter, *mgmt_lines, date=None):
    return Transcript(
        quarter=quarter,
        call_date=date,
        source_path="x",
        turns=[Turn(speaker="CEO", role="management", text=s, page=3) for s in mgmt_lines],
    )


def test_extract_promise_fields():
    t = T("Q4FY25", "We expect revenue growth of 18% to 20% in the coming financial year.")
    [p] = P.extract_promises("Acme", [t])
    assert (p.metric, p.target, p.deadline) == ("revenue growth", "18%", "FY26")
    assert p.citation.quarter == "Q4FY25"


def test_not_promises():
    t = T(
        "Q2FY25",
        "Our market share is around 33% and we will comment on that.",
        "There will be an impact on profitability of around INR 4.5 crores.",
        "Revenue grew 25% this quarter.",
    )
    assert P.extract_promises("Acme", [t]) == []


def test_check_kept_missed_dropped_pending():
    promise_call = T(
        "Q4FY25",
        "We expect EBITDA margin of 16% for FY26.",
        "We will reach market share of 40% by FY26.",
        "We will open 500 stores by FY27.",
    )
    later = T("Q4FY26", "EBITDA margin for the year stood at 17.1%.", "We are happy with demand.")
    ps = {p.metric: p for p in P.extract_promises("Acme", [promise_call])}
    today = dt.date(2026, 11, 28)
    ts = [promise_call, later]
    assert P.check_promise(ps["ebitda margin"], "Acme", ts, today).status == PromiseStatus.KEPT
    assert P.check_promise(ps["market share"], "Acme", ts, today).status == PromiseStatus.DROPPED
    assert P.check_promise(ps["stores"], "Acme", ts, today).status == PromiseStatus.PENDING
    later_bad = T("Q4FY26", "EBITDA margin for the year stood at 12%.")
    r = P.check_promise(ps["ebitda margin"], "Acme", [promise_call, later_bad], today)
    assert r.status == PromiseStatus.MISSED and r.actual == "12%"


def test_growth_not_compared_with_level():
    promise_call = T("Q1FY27", "We stay committed to EBITDA margin guidance of 11% for FY27.")
    later = T("Q4FY27", "Our EBITDA grew by 31% this quarter.")
    [p] = P.extract_promises("Acme", [promise_call])
    r = P.check_promise(p, "Acme", [promise_call, later], dt.date(2027, 6, 1))
    assert r.status != PromiseStatus.KEPT


def test_hedge_score_and_trend():
    t = T(
        "Q1FY26", "Demand could stay soft and we will face headwinds and delays. " + "Fine. " * 50
    )
    score, examples, words = hedge_score(t)
    assert score > 0 and examples
    c = Citation(source_doc="x", doc_type=DocType.CONCALL_TRANSCRIPT)
    qs = [
        QuarterTone(quarter=f"Q{i}FY26", hedging_score=s, citation=c)
        for i, s in enumerate([1, 1, 3, 3], 1)
    ]
    assert trend_summary(qs) == (
        "Cautious-language index rose from 1.00 (Q1FY26–Q2FY26 average) to 3.00 "
        "(Q3FY26–Q4FY26 average) per 1,000 words."
    )


def test_say_vs_do():
    pts = [
        ShareholdingPoint(date=dt.date(2026, 3, 31), promoter_pct=40.0),
        ShareholdingPoint(date=dt.date(2026, 6, 30), promoter_pct=35.0),
    ]
    acts = stake_actions(pts, "ACME")
    assert acts[0].pct_of_equity == 5.0
    docs = [
        Document(
            doc_type=DocType.PLEDGE_DISCLOSURE,
            date=dt.date(2026, 8, 1),
            title="creation of pledge on Promoter shares",
        )
    ]
    acts += announcement_actions(docs)
    t = T("Q1FY27", "We are very confident and see record demand ahead.", date=dt.date(2026, 7, 20))
    cs = find_contradictions("Acme", [t], acts, allotments=[])
    assert {c.action.action for c in cs} == {"promoter_stake_decrease", "pledge"}
    assert all("dilution" in c.explanation or "pledge" in c.explanation for c in cs)


def test_cautious_is_not_bullish():
    t = T("Q1FY27", "We remain cautiously optimistic about demand.", date=dt.date(2026, 7, 20))
    acts = stake_actions(
        [
            ShareholdingPoint(date=dt.date(2026, 3, 31), promoter_pct=40.0),
            ShareholdingPoint(date=dt.date(2026, 6, 30), promoter_pct=35.0),
        ],
        "A",
    )
    assert find_contradictions("Acme", [t], acts, []) == []


def test_zero_width_chars_removed():
    from redherring.parsing.pdf import _ZERO_WIDTH

    assert _ZERO_WIDTH.sub("", "Moderator:\u200b Hello") == "Moderator: Hello"


def test_bulleted_transcript_with_repeated_labels(tmp_path):
    """Ola's 2025 layout: every line bulleted, speaker labels on their own line and
    repeated on every page (they must not be mistaken for running headers)."""
    title = (
        "Acme Limited\nQ1 FY26 Earnings Conference Call\nJuly 14, 2025\nManagement:\n"
        "Mr. Ravi Kumar - Managing Director, Acme Limited\nPage 1 of 5"
    )
    pages = [title]
    for i in range(4):
        pages.append(
            "Acme Limited\nJuly 14, 2025\n-  Moderator - Mr. Abhishek:\n"
            "-   Welcome everyone.\n-   Mr. Ravi Kumar - Managing Director, Acme Limited:\n"
            f"-   We expect EBITDA margin of {10 + i}% for FY27.\n"
            "-  Management:\n-  Thank you for the question."
        )
    t = parse_transcript(_pdf(tmp_path / "b.pdf", pages))
    roles = {x.speaker: x.role for x in t.turns}
    assert t.quarter == "Q1FY26"
    assert roles["Moderator"] == "moderator" and roles["Management"] == "management"
    assert any(x.role == "management" and "EBITDA" in x.text for x in t.turns)
    assert len([x for x in t.turns if x.speaker == "Moderator"]) == 4


def test_cover_letter_only_maps_to_quarter(tmp_path):
    from redherring.parsing.transcript import website_reference

    letter = (
        "Sub: Transcript of Conference Call on the Un-Audited Financial Results for the\n"
        "quarter and nine months ended 31st December 2024, is available on the\n"
        "Company's website at www.example.com/in/en"
    )
    p = _pdf(tmp_path / "l.pdf", [letter])
    t = parse_transcript(p)
    assert t.quarter == "Q3FY25" and not t.turns
    assert website_reference(p) == "www.example.com/in/en"


# --- Fix 2: promise resolution rules -------------------------------------------------


def test_ambiguous_percent_is_not_a_promise():
    t = T(
        "Q3FY25",
        "Our estimate is that warranty as a percentage of revenue will be below 2%.",
        "We will see volumes rise as 20% of margin savings come in.",
    )
    assert P.extract_promises("Acme", [t]) == []


def test_missing_deadline_is_inferred_and_flagged():
    t = T("Q2FY25", "We will reach a market share of 30%.")
    [p] = P.extract_promises("Acme", [t])
    assert p.deadline == "Q2FY26" and p.deadline_inferred


def test_bare_quarter_deadline():
    t = T("Q4FY25", "And in our Q1 outlook, we expect revenue of about 800 crores.")
    [p] = P.extract_promises("Acme", [t])
    assert p.deadline == "Q1FY26" and not p.deadline_inferred


def test_past_deadline_never_pending():
    said = T("Q2FY25", "We will reach a market share of 30% by FY25.")
    later = T("Q2FY26", "Our market share remains healthy and we are gaining share.")
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, later], dt.date(2026, 11, 28))
    assert r.status == PromiseStatus.UNVERIFIED


def test_period_target_judged_on_its_own_period():
    said = T("Q4FY24", "We expect EBITDA margin of 16% for FY24.")
    next_year = T("Q2FY25", "The EBITDA margin for Q2 FY25 stood at 18.8%.")
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, next_year], dt.date(2026, 1, 1))
    assert r.status != PromiseStatus.KEPT  # an FY25 number can't settle an FY24 target


def test_hypothetical_and_narrow_scope_actuals_rejected():
    said = T("Q4FY25", "We expect consolidated revenue of 800 crores in Q1.")
    later = T(
        "Q1FY26",
        "A 1,000 crore revenue means about 60,000 units.",
        "Auto revenue grew to 900 crores this quarter.",
        "Uniclan, our subsidiary, reported revenue of 820 crores for the quarter.",
    )
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, later], dt.date(2026, 1, 1))
    assert r.status == PromiseStatus.UNVERIFIED


def test_incomparable_number_ignored():
    assert not P.comparable(470, 100, "crore")  # a segment target vs company revenue
    assert P.comparable(6, 3, "gwh")  # beating a capacity target
    assert not P.comparable(17.5, 8, "%")


def test_sequential_growth_not_compared_with_yoy_target():
    said = T("Q4FY25", "We expect revenue growth of 18% for FY26.")
    later = T("Q1FY26", "Operating revenues grew by 10.5% from Rs.508 crores in Q4 FY25.")
    [p] = P.extract_promises("Acme", [said])
    r = P.check_promise(p, "Acme", [said, later], dt.date(2026, 11, 28))
    assert r.status != PromiseStatus.MISSED


def test_tone_resolution_and_context():
    from redherring.analysis.tone import sentence_score

    assert sentence_score("Most of the service challenges are now behind us.") == 0
    assert sentence_score("Many people on this call might not have heard us in our roadshows.") == 0
    assert sentence_score("Visibility is limited and it is difficult to predict demand.") == 4
    assert sentence_score("We may be making forward- looking statements.") >= 0  # filtered upstream
    t = T(
        "Q1FY26",
        "We may be making some forward- looking statements with uncertainties.",
        "It is too early to say how demand will behave.",
        "Fine. " * 60,
    )
    _, examples, _ = hedge_score(t)
    assert examples == ["It is too early to say how demand will behave."]


def test_pledge_purpose_is_quoted_from_the_filing():
    from redherring.analysis.say_vs_do import pledge_purpose

    text = (
        "CIN - L74 Annexure - A Company Statement: “Ola Electric promoter X has pledged "
        "4.32% stake in the company, to participate in the rights issue. This pledge is "
        "solely to fund his subscription to the issue; no shares are being sold."
    )
    q = pledge_purpose(text)
    assert q.startswith("“Ola Electric promoter") and "solely to fund" in q
    assert pledge_purpose("Board meeting outcome. Dividend declared.") is None


def test_hypothetical_is_not_a_confident_statement():
    from redherring.analysis.say_vs_do import bullish_statements

    t = T(
        "Q3FY26",
        "Our breakeven reduces, which means we would be very confident of profits.",
        "We are very confident about demand this year.",
        date=dt.date(2026, 2, 13),
    )
    assert [s for s, _ in bullish_statements(t)] == [
        "We are very confident about demand this year."
    ]


def test_every_scored_quarter_has_examples():
    t = T("Q2FY26", "Demand softness may persist next quarter. " + "Fine. " * 80)
    score, examples, _ = hedge_score(t)
    assert score > 0 and examples == ["Demand softness may persist next quarter."]


def test_achievements_and_past_problems_are_not_cautious():
    from redherring.analysis.tone import sentence_score

    for s in [
        "Despite a challenging commodity environment, we sustained Auto gross margin at 30.5%.",
        "Now, the ASP is improving because we are able to increase attachments, as well as to "
        "some extent pricing.",
        "Over the last quarter, we had a bit of a capacity challenge in service.",
        "The service challenges are now behind us.",
        "First, earlier we could get an inverted-duty refund only for the raw material part.",
        "We could minimize the impact on margins during this quarter.",
    ]:
        assert sentence_score(s) == 0, s
    assert sentence_score("We will not share a number today.") == 2
    assert sentence_score("It will take a couple of years, and I am not giving any timeline.") == 2
    # forward uncertainty outweighs a mention of a challenge
    assert sentence_score("Demand may stay weak.") > sentence_score(
        "We will keep working on the challenge."
    )


def test_trend_headline_reproducible_from_quarters():
    import re

    c = Citation(source_doc="x", doc_type=DocType.CONCALL_TRANSCRIPT)
    vals = [1.51, 1.26, 1.02, 1.02, 2.39, 1.95]
    qs = [QuarterTone(quarter=f"Q{i % 4 + 1}FY{25 + i // 4}", hedging_score=v, citation=c)
          for i, v in enumerate(vals)]  # fmt: skip
    nums = [float(x) for x in re.findall(r"(\d+\.\d\d) \(", trend_summary(qs))]
    assert nums == [round((1.51 + 1.26) / 2, 2), round((2.39 + 1.95) / 2, 2)]


# --- say vs do severity rules ---------------------------------------------------------


def _pts(*rows):
    return [ShareholdingPoint(date=d, promoter_pct=p, promoter_shares=s, total_shares=t)
            for d, p, s, t in rows]  # fmt: skip


def test_dilution_vs_selling_split_and_severity():
    from redherring.analysis.say_vs_do import severity_for

    # same promoter shares, more shares outstanding: pure dilution
    [a] = stake_actions(
        _pts(
            (dt.date(2026, 3, 31), 34.59, 1_525_871_897, 4_410_829_885),
            (dt.date(2026, 6, 30), 32.97, 1_525_871_897, 4_628_408_313),
        ),
        "X",
    )
    assert a.sold_pct == 0.0 and a.dilution_pct == 1.62
    assert severity_for(a) == (Severity.LOW, "dilution, not selling")
    # fewer promoter shares, total unchanged: selling
    [b] = stake_actions(
        _pts(
            (dt.date(2026, 3, 31), 70.39, 42_717_319, 60_688_336),
            (dt.date(2026, 6, 30), 63.39, 38_469_135, 60_688_336),
        ),
        "X",
    )
    assert b.sold_pct == 7.0 and severity_for(b) == (Severity.HIGH, "shares sold")
    assert "None of it is dilution" in b.detail
    # no counts: can't tell
    [c] = stake_actions(
        [
            ShareholdingPoint(date=dt.date(2026, 3, 31), promoter_pct=40.0),
            ShareholdingPoint(date=dt.date(2026, 6, 30), promoter_pct=39.0),
        ],
        "X",
    )
    assert severity_for(c)[0] == Severity.MEDIUM


def test_pledge_severity_explained_by_filing():
    from redherring.analysis.say_vs_do import severity_for
    from redherring.models import InsiderAction

    cite_ = Citation(source_doc="x", doc_type=DocType.PLEDGE_DISCLOSURE)
    benign = InsiderAction(
        action="pledge",
        actor="P",
        date=dt.date(2026, 10, 4),
        citation=cite_,
        detail="This pledge is solely to fund his subscription to the issue",
    )
    bare = benign.model_copy(update={"detail": None})
    invoked = benign.model_copy(update={"action": "pledge_invocation"})
    assert severity_for(benign) == (Severity.LOW, "explained by filing")
    assert severity_for(bare)[0] == Severity.MEDIUM
    assert severity_for(invoked)[0] == Severity.HIGH


def test_shp_counts_both_xbrl_formats():
    from redherring.sources.exchange import parse_shp_counts

    new = (
        '<in-bse-shp:NumberOfShares contextRef="ShareholdingOfPromoterAndPromoterGroup_ContextI"'
        ' unitRef="u">1624086172</in-bse-shp:NumberOfShares><in-bse-shp:NumberOfShares '
        'contextRef="ShareholdingPattern_ContextI" unitRef="u">4998680978'
        "</in-bse-shp:NumberOfShares>"
    )
    old = new.replace("_ContextI", "I")
    want = {"promoter_shares": 1624086172, "total_shares": 4998680978}
    assert parse_shp_counts(new) == want and parse_shp_counts(old) == want
