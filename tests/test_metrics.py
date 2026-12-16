import json
import pandas as pd
import pytest
import metrics as M


@pytest.fixture
def tiny(tmp_path):
    """Four accounts with hand-checkable answers."""
    (tmp_path / "accounts.csv").write_text(
        "account_id,name,channel,plan,signup_month,churn_month\n"
        "A1,One,organic,starter,2025-11,\nA2,Two,partners,growth,2025-11,\n"
        "A3,Three,organic,pro,2025-11,2025-12\nA4,Four,paid_search,growth,2025-12,\n")
    (tmp_path / "subscriptions_monthly.csv").write_text(
        "month,account_id,plan,mrr\n"
        "2025-11,A1,starter,100\n2025-11,A2,growth,400\n2025-11,A3,pro,900\n"
        "2025-12,A1,starter,80\n2025-12,A2,growth,500\n2025-12,A4,growth,400\n")
    (tmp_path / "marketing.csv").write_text(
        "month,channel,spend,trials,conversions\n2025-12,organic,0,10,1\n2025-12,paid_search,3000,10,2\n")
    (tmp_path / "expenses.csv").write_text(
        "month,category,type,amount\n2025-12,hosting,cogs,98\n2025-12,payroll,opex,2000\n")
    (tmp_path / "company.json").write_text(json.dumps(
        {"name": "T", "currency": "USD", "opening_month": "2025-11", "opening_cash": 10000, "months": ["2025-12"]}))
    return M.load(tmp_path)


def test_bridge_by_hand(tiny):
    b = M.mrr_bridge(tiny, "2025-12")
    assert b == {"starting_mrr": 1400, "new": 400, "expansion": 100, "contraction": 20,
                 "churned": 900, "net_new": -420, "ending_mrr": 980}


def test_metrics_by_hand(tiny):
    assert M.mrr(tiny)["2025-12"] == 980
    assert M.logo_churn(tiny)["2025-12"] == pytest.approx(1 / 3)
    assert M.nrr(tiny)["2025-12"] == pytest.approx((1400 + 100 - 20 - 900) / 1400)
    assert M.trial_to_paid(tiny)["2025-12"] == pytest.approx(3 / 20)
    assert M.cac(tiny)["2025-12"] == pytest.approx(1000)
    assert M.gross_margin(tiny)["2025-12"] == pytest.approx((980 - 98) / 980)
    assert M.net_burn(tiny)["2025-12"] == pytest.approx(2098 - 980)
    assert M.runway(tiny)["2025-12"] == pytest.approx((10000 - 1118) / 1118)


def test_bridge_sums_every_month():
    d = M.load()
    m = M.mrr(d)
    for month in d.months:
        b = M.mrr_bridge(d, month)
        assert b["ending_mrr"] - b["starting_mrr"] == pytest.approx(b["net_new"])
        assert b["ending_mrr"] == m[month]


def test_independent_pandas_check():
    d = M.load()
    s = d.subs.pivot_table(index="account_id", columns="month", values="mrr", fill_value=0)
    for i, month in enumerate(d.months):
        prev = d.all_months[i]
        churned = ((s[prev] > 0) & (s[month] == 0)).sum() / (s[prev] > 0).sum()
        assert M.logo_churn(d)[month] == pytest.approx(churned)


def test_sane_ranges():
    d = M.load()
    assert M.mrr(d)[d.months].between(150_000, 300_000).all()
    assert M.gross_margin(d).between(0.7, 0.9).all()
    assert M.logo_churn(d).between(0, 0.1).all()
    assert (M.runway(d) > 0).all()
