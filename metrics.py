"""The single source of numbers.

Every metric is one pure function of the data. The dashboard and the agent's
tools both call these functions, so the two can never disagree.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"


@dataclass
class Data:
    accounts: pd.DataFrame
    subs: pd.DataFrame          # month, account_id, plan, mrr (one row per paying account per month)
    marketing: pd.DataFrame     # month, channel, spend, trials, conversions
    expenses: pd.DataFrame      # month, category, type (cogs/opex), amount
    company: dict

    @property
    def months(self) -> list[str]:
        return self.company["months"]

    @property
    def all_months(self) -> list[str]:
        return [self.company["opening_month"]] + self.months


def load(data_dir: Path = DATA_DIR) -> Data:
    return Data(
        accounts=pd.read_csv(data_dir / "accounts.csv", dtype=str).fillna(""),
        subs=pd.read_csv(data_dir / "subscriptions_monthly.csv", dtype={"month": str}),
        marketing=pd.read_csv(data_dir / "marketing.csv", dtype={"month": str}),
        expenses=pd.read_csv(data_dir / "expenses.csv", dtype={"month": str}),
        company=json.loads((data_dir / "company.json").read_text()),
    )


def _prev(d: Data, month: str) -> str:
    m = d.all_months
    return m[m.index(month) - 1]


def _subs(d: Data, plan: str | None = None, channel: str | None = None) -> pd.DataFrame:
    s = d.subs
    if plan:
        s = s[s.plan == plan]
    if channel:
        ids = set(d.accounts.loc[d.accounts.channel == channel, "account_id"])
        s = s[s.account_id.isin(ids)]
    return s


# ---------- Growth ----------

def mrr(d: Data, plan=None, channel=None) -> pd.Series:
    """Monthly recurring revenue: sum of all paying accounts' MRR."""
    s = _subs(d, plan, channel).groupby("month").mrr.sum()
    return s.reindex(d.all_months, fill_value=0).astype(float)


def mom_growth(d: Data, plan=None, channel=None) -> pd.Series:
    """Month-on-month MRR growth (%)."""
    return mrr(d, plan, channel).pct_change().reindex(d.months)


def mrr_bridge(d: Data, month: str, plan=None, channel=None) -> dict:
    """Split the change in MRR into new, expansion, contraction and churned."""
    s = _subs(d, plan, channel)
    prev = s[s.month == _prev(d, month)].set_index("account_id").mrr
    cur = s[s.month == month].set_index("account_id").mrr
    both = prev.index.intersection(cur.index)
    diff = cur[both] - prev[both]
    out = {
        "starting_mrr": float(prev.sum()),
        "new": float(cur[cur.index.difference(prev.index)].sum()),
        "expansion": float(diff[diff > 0].sum()),
        "contraction": float(-diff[diff < 0].sum()),
        "churned": float(prev[prev.index.difference(cur.index)].sum()),
    }
    out["net_new"] = out["new"] + out["expansion"] - out["contraction"] - out["churned"]
    out["ending_mrr"] = float(cur.sum())
    return out


def net_new_mrr(d: Data, plan=None, channel=None) -> pd.Series:
    """New + expansion - contraction - churned MRR."""
    return pd.Series({m: mrr_bridge(d, m, plan, channel)["net_new"] for m in d.months})


# ---------- Acquisition ----------

def trial_to_paid(d: Data, channel=None) -> pd.Series:
    """Share of trials started in the month that converted to paid (%)."""
    mk = d.marketing if not channel else d.marketing[d.marketing.channel == channel]
    g = mk.groupby("month")[["trials", "conversions"]].sum().reindex(d.months)
    return g.conversions / g.trials


def cac(d: Data, channel=None) -> pd.Series:
    """Customer acquisition cost: marketing spend / customers won in the month. Blended unless a channel is given."""
    mk = d.marketing if not channel else d.marketing[d.marketing.channel == channel]
    g = mk.groupby("month")[["spend", "conversions"]].sum().reindex(d.months)
    return g.spend / g.conversions.replace(0, float("nan"))


# ---------- Retention ----------

def logo_churn(d: Data, plan=None, channel=None) -> pd.Series:
    """Share of last month's paying accounts that stopped paying this month (%)."""
    s = _subs(d, plan, channel)
    out = {}
    for m in d.months:
        prev = set(s.loc[s.month == _prev(d, m), "account_id"])
        cur = set(s.loc[s.month == m, "account_id"])
        out[m] = len(prev - cur) / len(prev) if prev else float("nan")
    return pd.Series(out)


def nrr(d: Data, plan=None, channel=None) -> pd.Series:
    """Monthly net revenue retention: this month's MRR from last month's accounts / their MRR last month (%)."""
    out = {}
    for m in d.months:
        b = mrr_bridge(d, m, plan, channel)
        out[m] = (b["starting_mrr"] + b["expansion"] - b["contraction"] - b["churned"]) / b["starting_mrr"]
    return pd.Series(out)


# ---------- Unit economics ----------

def _exp(d: Data, kind: str) -> pd.Series:
    e = d.expenses[d.expenses.type == kind] if kind != "all" else d.expenses
    return e.groupby("month").amount.sum().reindex(d.months).astype(float)


def gross_margin(d: Data) -> pd.Series:
    """(Revenue - cost of revenue) / revenue (%). Revenue = MRR; cost = hosting + customer support."""
    rev = mrr(d).reindex(d.months)
    return (rev - _exp(d, "cogs")) / rev


def cac_payback(d: Data) -> pd.Series:
    """Months of gross profit from one average customer needed to earn back its CAC."""
    rev = mrr(d).reindex(d.months)
    accts = d.subs.groupby("month").account_id.nunique().reindex(d.months)
    arpa = rev / accts
    return cac(d) / (arpa * gross_margin(d))


# ---------- Cash ----------

def net_burn(d: Data) -> pd.Series:
    """Total expenses - revenue in the month (positive = cash going out)."""
    return _exp(d, "all") - mrr(d).reindex(d.months)


def cash_balance(d: Data) -> pd.Series:
    return d.company["opening_cash"] - net_burn(d).cumsum()


def runway(d: Data) -> pd.Series:
    """Months of cash left at this month's net burn."""
    return cash_balance(d) / net_burn(d)


# ---------- Registry ----------
# name -> (function, unit, description, allowed breakdowns)
METRICS = {
    "mrr": (mrr, "usd", "Monthly recurring revenue", ["plan", "channel"]),
    "mom_growth": (mom_growth, "pct", "Month-on-month MRR growth", ["plan", "channel"]),
    "net_new_mrr": (net_new_mrr, "usd", "New + expansion - contraction - churned MRR", ["plan", "channel"]),
    "trial_to_paid": (trial_to_paid, "pct", "Trials that converted to paid", ["channel"]),
    "cac": (cac, "usd", "Marketing spend per new customer", ["channel"]),
    "logo_churn": (logo_churn, "pct", "Share of customers lost in the month", ["plan", "channel"]),
    "nrr": (nrr, "pct", "Monthly net revenue retention", ["plan", "channel"]),
    "gross_margin": (gross_margin, "pct", "Gross margin after hosting and support", []),
    "cac_payback": (cac_payback, "months", "Months to earn back CAC from gross profit", []),
    "net_burn": (net_burn, "usd", "Cash out minus cash in", []),
    "runway": (runway, "months", "Months of cash left at current burn", []),
}
# "net_burn" and "runway" are reported together as one metric (burn and runway), giving 10 metrics.

PLANS = ["starter", "growth", "pro"]
CHANNELS = ["organic", "paid_search", "partners", "outbound"]


def series(d: Data, name: str, plan=None, channel=None) -> pd.Series:
    fn, _, _, allowed = METRICS[name]
    kwargs = {}
    if plan:
        if "plan" not in allowed:
            raise ValueError(f"{name} has no plan breakdown")
        kwargs["plan"] = plan
    if channel:
        if "channel" not in allowed:
            raise ValueError(f"{name} has no channel breakdown")
        kwargs["channel"] = channel
    return fn(d, **kwargs).reindex(d.months)
