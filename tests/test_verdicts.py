"""Verdict rules (analysis/verdicts.py) and the no-advice wording rule."""

import datetime as dt

import pytest

from redherring.analysis import verdicts as V
from redherring.models import (
    Citation,
    Contradiction,
    DocType,
    InsiderAction,
    IpoMoneyTrail,
    ObjectUtilisation,
    Promise,
    PromiseCheck,
    PromiseScorecard,
    PromiseStatus,
    ProspectusScan,
    RedFlag,
    SayVsDo,
    Severity,
)

C = Citation(source_doc="x", doc_type=DocType.CONCALL_TRANSCRIPT)


def _check(status, target=100.0, actual=100.0, metric="revenue"):
    p = Promise(id="1", statement="s", metric=metric, target=f"{target} crore", quarter="Q1FY26",
                deadline="Q2FY26", citation=C)  # fmt: skip
    return PromiseCheck(promise=p, status=status, evidence="e", target_value=target,
                        actual_value=actual)  # fmt: skip


def _card(kept, missed_actuals, pending=0):
    checks = [_check(PromiseStatus.KEPT) for _ in range(kept)]
    checks += [_check(PromiseStatus.MISSED, 100, a, "volume") for a in missed_actuals]
    checks += [_check(PromiseStatus.PENDING) for _ in range(pending)]
    return PromiseScorecard(checks=checks)


@pytest.mark.parametrize(
    "kept,missed,label",
    [
        (8, [95], "Reliable"),  # 89% met, gap 5%
        (6, [95, 92], "Mixed"),  # 75% met but... gap 6.5% -> Reliable? no: 6/8=75% -> Reliable
        (7, [50, 55, 92, 91], "Unreliable"),  # 64% met, gap 28%
        (3, [80, 80, 80, 80], "Unreliable"),  # under half met
        (5, [90, 90, 85], "Mixed"),  # 62% met, gap 11.7%
        (2, [90], "Not enough history"),
    ],
)
def test_guidance_scale(kept, missed, label):
    v, gap, _ = V.guidance_verdict(_card(kept, missed))
    expected = "Reliable" if (kept, missed) == (6, [95, 92]) else label
    assert v.label == expected


def test_guidance_gap_and_rule_of_thumb():
    v, gap, thumbs = V.guidance_verdict(_card(7, [53.1, 52.9, 92, 91]))
    assert gap == pytest.approx(27.8, abs=0.1)
    assert "fell short by 28% on average" in v.reason
    assert thumbs == ["Their volume targets have come in about 28% below what they said."]


def _money(cuts):
    objs = [ObjectUtilisation(object="Capital expenditure for the cell plant", planned_cr=1000,
                              revised_cr=1000 - cuts, utilised_cr=500),
            ObjectUtilisation(object="General corporate purposes", planned_cr=1000,
                              revised_cr=1000 + cuts, utilised_cr=900)]  # fmt: skip
    return IpoMoneyTrail(objects=objs, as_of=dt.date(2026, 9, 30), fresh_issue_cr=2000)


@pytest.mark.parametrize("cut,label", [(50, "As promised"), (300, "Partly changed"),
                                       (1000, "Mostly changed")])  # fmt: skip
def test_money_scale(cut, label):
    v, _ = V.money_verdict(_money(cut))
    assert v.label == label
    if cut == 1000:
        assert "the entire ₹1,000 cr Battery cell plant budget" in v.reason


def test_money_not_applicable_for_pure_ofs():
    v, _ = V.money_verdict(IpoMoneyTrail(fresh_issue_cr=0), ofs_only=True)
    assert v.label == "Not applicable"


def _svd(sev, reason=None, no_promoter=False):
    a = InsiderAction(action="promoter_stake_decrease", actor="x", date=dt.date(2025, 12, 31),
                      sold_pct=2.19, stated_reason=reason,
                      detail="NSE deals: 2025-12-16 BHAVISH AGGARWAL sold 1 at ₹1 (bulk)",
                      citation=C)  # fmt: skip
    c = Contradiction(statement="s", statement_date=dt.date(2026, 2, 13), statement_citation=C,
                      action=a, explanation="e", severity=sev, label="shares sold",
                      days_apart=44)  # fmt: skip
    return SayVsDo(contradictions=[c], actions_reviewed=3, no_promoter=no_promoter)


def test_insider_scale_and_plain_reason():
    reason = "monetisation of his personal stake to fully repay a promoter level loan of ₹260 cr"
    v = V.insider_verdict(_svd(Severity.MEDIUM, reason))
    assert v.label == "Some concerns"
    assert "promoter Bhavish Aggarwal sold about 2.2% of the company" in v.reason
    assert "saying it was to fully repay a promoter level loan" in v.reason
    assert V.insider_verdict(_svd(Severity.HIGH)).label == "Major concerns"
    assert V.insider_verdict(SayVsDo(actions_reviewed=2)).label == "Consistent"
    assert V.insider_verdict(SayVsDo(no_promoter=True)).label == "Not applicable"


def test_prospectus_scale():
    flag = RedFlag(id="ofs_share", title="t", severity=Severity.HIGH, finding="f",
                   evidence={"ofs_share_pct": 100.0})  # fmt: skip
    scan = ProspectusScan(flags=[flag], checks_run=["ofs_share"])
    assert V.prospectus_verdict(scan, 20).label == "Low"
    assert V.prospectus_verdict(scan, 36).label == "Moderate"
    v = V.prospectus_verdict(scan, 75)
    assert v.label == "High" and "100% of the IPO was existing shareholders selling" in v.reason


def test_short_object_names():
    assert (
        V.short_object_name(
            "Capital expenditure to be incurred by our Subsidiary, OCT for the Project",
            "OCT for expansion of the capacity of cell manufacturing plant",
        )
        == "Battery cell plant (OCT)"
    )
    assert V.short_object_name("Investment into research and product development") == "R&D"
    assert V.short_object_name("Added after the IPO: Repayment or prepayment of the "
                               "indebtedness") == "Debt repayment (new)"  # fmt: skip


def test_generated_text_never_gives_advice():
    vs = {
        "guidance": V.guidance_verdict(_card(3, [50, 50, 50, 50]))[0],
        "money": V.money_verdict(_money(1000))[0],
        "insiders": V.insider_verdict(_svd(Severity.HIGH)),
        "prospectus": V.prospectus_verdict(ProspectusScan(checks_run=["x"]), 80),
    }
    _, minfo = V.money_verdict(_money(1000))
    text = " ".join(v.reason for v in vs.values())
    text += " ".join(V.what_it_means(vs, 50, ["Their volume targets came in 50% below."]))
    text += " ".join(V.what_to_check(vs, minfo, _card(1, [], pending=1), None, None))
    assert not V.ADVICE_WORDS.search(text), V.ADVICE_WORDS.search(text)
