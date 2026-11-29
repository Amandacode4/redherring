"""Each red-flag check is a pure function; test it on hand-built inputs."""

import pytest

from redherring.analysis import red_flags as rf
from redherring.analysis.red_flags import ProspectusData
from redherring.models import DocType, Severity
from redherring.parsing.financials import Financials, LineItem
from redherring.parsing.offer import (
    Concentration,
    ContingentLiabilities,
    LitigationSummary,
    ObjectItem,
    ObjectsOfIssue,
    OfferStructure,
    PromoterHolding,
    RelatedPartySummary,
)

FYS = ["FY2021", "FY2022", "FY2023"]


def item(name, vals, page=10):
    return LineItem(
        name=name,
        page=page,
        page_label=str(page - 4),
        values=dict(zip(FYS, vals, strict=True)),
        full_years=FYS,
    )


def data(**kw):
    fin = kw.pop("fin", {})
    return ProspectusData(
        source_doc="Acme Limited - Prospectus",
        doc_type=DocType.PROSPECTUS,
        financials=Financials(source_path="x.pdf", items={k: item(k, v) for k, v in fin.items()}),
        **kw,
    )


# 1 -------------------------------------------------------------------------------------
def test_profit_without_cash_latest_year_is_high():
    r = rf.profit_without_cash(data(fin={"pat": [10, 20, 30], "cfo": [12, 25, -5]}))
    assert r.flag.severity == Severity.HIGH
    assert r.flag.evidence["cfo_FY2023_cr"] == -5
    assert r.flag.citations[0].page == 10 and r.flag.citations[0].page_label == "6"


def test_profit_without_cash_older_year_is_medium():
    r = rf.profit_without_cash(data(fin={"pat": [10, 20, 30], "cfo": [-1, 25, 40]}))
    assert r.flag.severity == Severity.MEDIUM


def test_profit_without_cash_weak_conversion():
    r = rf.profit_without_cash(data(fin={"pat": [10, 20, 30], "cfo": [2, 5, 10]}))
    assert r.flag.severity == Severity.MEDIUM and r.flag.evidence["cfo_to_pat_3y"] == 0.28


def test_profit_without_cash_ignores_losses_and_passes_healthy():
    assert (
        rf.profit_without_cash(data(fin={"pat": [-10, -20, -5], "cfo": [-1, -2, -3]})).flag is None
    )
    assert rf.profit_without_cash(data(fin={"pat": [10, 20, 30], "cfo": [9, 22, 31]})).flag is None


def test_profit_without_cash_skips_without_data():
    assert rf.profit_without_cash(data(fin={"pat": [1, 2, 3]})).skipped


# 2 -------------------------------------------------------------------------------------
def test_pre_ipo_jump_profit_doubles_faster_than_revenue():
    r = rf.pre_ipo_jump(data(fin={"revenue": [100, 110, 120], "pat": [5, 6, 20]}))
    assert r.flag and r.flag.severity == Severity.HIGH  # revenue grew only 9%


def test_pre_ipo_jump_revenue_spike():
    r = rf.pre_ipo_jump(data(fin={"revenue": [100, 110, 200], "pat": [5, 6, 7]}))
    assert r.flag and "revenue growth jumped" in r.flag.finding


def test_pre_ipo_jump_turnaround():
    r = rf.pre_ipo_jump(data(fin={"revenue": [100, 120, 140], "pat": [-5, -2, 3]}))
    assert r.flag and "swung from a loss" in r.flag.finding


def test_pre_ipo_jump_steady_growth_passes():
    assert rf.pre_ipo_jump(data(fin={"revenue": [100, 130, 165], "pat": [10, 13, 17]})).flag is None


# 3 -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "fresh,ofs,sev", [(0, 100, Severity.HIGH), (40, 60, Severity.MEDIUM), (60, 40, None)]
)
def test_ofs_share(fresh, ofs, sev):
    o = OfferStructure(page=5, fresh_issue_cr=fresh, ofs_cr=ofs, fresh_shares=1, ofs_shares=1)
    r = rf.ofs_share(data(offer=o))
    assert (r.flag.severity if r.flag else None) == sev


def test_ofs_share_falls_back_to_share_counts():
    o = OfferStructure(page=5, fresh_shares=10, ofs_shares=90)
    r = rf.ofs_share(data(offer=o))
    assert r.flag.evidence["basis"] == "shares" and r.flag.evidence["ofs_share_pct"] == 90.0


# 4 -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pre,post,sev",
    [
        (100, 82.5, Severity.HIGH),
        (45, 36.8, Severity.MEDIUM),
        (60, 55, None),
        (32, 28, Severity.MEDIUM),
    ],
)
def test_promoter_drop(pre, post, sev):
    r = rf.promoter_drop(data(promoter=PromoterHolding(page=3, pre_pct=pre, post_pct=post)))
    assert (r.flag.severity if r.flag else None) == sev


def test_promoter_drop_skips_without_post():
    r = rf.promoter_drop(data(promoter=PromoterHolding(page=3, pre_pct=30)))
    assert r.skipped and "pre-offer" in r.skipped


# 5 -------------------------------------------------------------------------------------
def _objects(repay, net):
    return ObjectsOfIssue(
        page=4,
        net_proceeds_cr=net,
        items=[
            ObjectItem(name="Repayment of borrowings", amount_cr=repay),
            ObjectItem(name="Capex", amount_cr=net - repay),
        ],
    )


def test_debt_vs_proceeds_high_leverage():
    r = rf.debt_vs_proceeds(data(fin={"total_borrowings": [1, 2, 300], "net_worth": [1, 1, 100]}))
    assert r.flag.severity == Severity.HIGH and r.flag.evidence["debt_to_equity"] == 3.0


def test_debt_vs_proceeds_repayment_share():
    r = rf.debt_vs_proceeds(
        data(
            fin={"total_borrowings": [1, 2, 50], "net_worth": [1, 1, 100]},
            objects=_objects(40, 100),
        )
    )
    assert r.flag and r.flag.evidence["debt_repayment_share_of_net_proceeds_pct"] == 40.0


def test_debt_vs_proceeds_repay_more_than_owed():
    r = rf.debt_vs_proceeds(
        data(
            fin={"total_borrowings": [1, 2, 10], "net_worth": [1, 1, 100]},
            objects=_objects(20, 200),
        )
    )
    assert r.flag.severity == Severity.HIGH and "exceeds" in r.flag.finding


def test_debt_vs_proceeds_clean():
    r = rf.debt_vs_proceeds(
        data(
            fin={"total_borrowings": [1, 2, 10], "net_worth": [1, 1, 100]}, objects=_objects(5, 100)
        )
    )
    assert r.flag is None


# 6 -------------------------------------------------------------------------------------
def test_concentration_customers_high():
    c = Concentration(page=40, party="customers", top_n=5, share_pct=72.0, quote="top five ...")
    assert rf.concentration(data(concentration=[c])).flag.severity == Severity.HIGH


def test_concentration_skipped_when_not_disclosed():
    assert rf.concentration(data()).skipped


# 7 -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "txn,basis,sev",
    [
        (60, "stated total", Severity.HIGH),
        (60, "sum of rows", Severity.MEDIUM),  # an estimate is never HIGH
        (20, "stated total", Severity.MEDIUM),
        (5, "stated total", None),
    ],
)
def test_rpt_vs_revenue(txn, basis, sev):
    rpt = RelatedPartySummary(page=8, fiscal="FY2023", transactions_cr=txn, basis=basis, rows=4)
    r = rf.rpt_vs_revenue(data(fin={"revenue": [50, 80, 100]}, rpt=rpt))
    assert (r.flag.severity if r.flag else None) == sev


def test_rpt_balances_do_not_count_toward_severity():
    rpt = RelatedPartySummary(
        page=8, fiscal="FY2023", transactions_cr=5, balances_cr=500, basis="sum of rows", rows=4
    )
    assert rf.rpt_vs_revenue(data(fin={"revenue": [50, 80, 100]}, rpt=rpt)).flag is None


# 8 -------------------------------------------------------------------------------------
def test_contingent_uses_larger_not_sum():
    r = rf.contingent_vs_networth(
        data(
            fin={"net_worth": [1, 1, 100]},
            contingent=ContingentLiabilities(page=9, total_cr=20),
            litigation=LitigationSummary(page=9, cases=3, amount_cr=20),
        )
    )
    assert (
        r.flag.severity == Severity.MEDIUM and r.flag.evidence["exposure_to_net_worth_pct"] == 20.0
    )


def test_contingent_small_passes():
    r = rf.contingent_vs_networth(
        data(fin={"net_worth": [1, 1, 100]}, contingent=ContingentLiabilities(page=9, total_cr=2))
    )
    assert r.flag is None


def test_all_checks_run_on_empty_data_without_crashing():
    results = rf.run_checks(data())
    assert len(results) == 8
    assert all(r.flag is None for r in results)


def test_no_advice_language():
    o = OfferStructure(page=5, fresh_issue_cr=0, ofs_cr=100, fresh_shares=0, ofs_shares=1)
    text = rf.ofs_share(data(offer=o)).flag.finding.lower()
    for word in ("buy", "sell ", "avoid", "invest in"):
        assert word not in text


def test_profit_without_cash_skipped_for_lenders():
    d = data(fin={"pat": [10, 20, 30], "cfo": [-50, -80, -120]})
    d.is_lender = True
    r = rf.profit_without_cash(d)
    assert r.flag is None and "lender" in r.skipped


def test_split_object_parent_is_dropped():
    from redherring.parsing.offer import ObjectItem, drop_split_parents

    items = [ObjectItem(name="1. Debt", amount_cr=164.8),
             ObjectItem(name="2. Investment in Scootsy for (a) and (b)", amount_cr=1178.7),
             ObjectItem(name="(a) expansion of dark stores", amount_cr=755.4),
             ObjectItem(name="(b) lease payments for dark stores", amount_cr=423.3),
             ObjectItem(name="3. Technology", amount_cr=703.4)]  # fmt: skip
    assert [i.amount_cr for i in drop_split_parents(items)] == [164.8, 755.4, 423.3, 703.4]
