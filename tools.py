"""The seven read-only tools the agent can use.

The agent never sees raw data. Every number it reports comes from metrics.py
through one of these functions. Each returns small, plain JSON with a unit.
"""
from __future__ import annotations

import metrics as M

_DATA: M.Data | None = None


def data() -> M.Data:
    global _DATA
    if _DATA is None:
        _DATA = M.load()
    return _DATA


def _r(v, unit):
    if v != v:  # NaN
        return None
    return round(float(v), 4 if unit == "pct" else 2 if unit == "months" else 0)


def _check_month(month: str):
    if month not in data().months:
        return {"error": f"Unknown month {month}. Valid: {data().months[0]} to {data().months[-1]}"}


def _check_metric(metric: str):
    if metric not in M.METRICS:
        return {"error": f"Unknown metric {metric}. Call list_metrics."}


def list_metrics() -> dict:
    """List every metric with its unit, description and allowed breakdowns, plus the months available."""
    d = data()
    return {
        "company": d.company["name"], "description": d.company["description"], "currency": d.company["currency"],
        "months": [d.months[0], d.months[-1]], "plans": M.PLANS, "channels": M.CHANNELS,
        "metrics": [{"name": k, "unit": u, "description": desc, "breakdowns": b}
                    for k, (_, u, desc, b) in M.METRICS.items()],
    }


def get_metric(metric: str, start_month: str | None = None, end_month: str | None = None,
               plan: str | None = None, channel: str | None = None) -> dict:
    """Monthly values of one metric between two months, optionally for one plan or one acquisition channel."""
    if (e := _check_metric(metric)):
        return e
    d = data()
    start, end = start_month or d.months[0], end_month or d.months[-1]
    for m in (start, end):
        if (e := _check_month(m)):
            return e
    try:
        s = M.series(d, metric, plan, channel)
    except ValueError as err:
        return {"error": str(err)}
    unit = M.METRICS[metric][1]
    s = s[(s.index >= start) & (s.index <= end)]
    return {"metric": metric, "unit": unit, "plan": plan, "channel": channel,
            "values": [{"month": m, "value": _r(v, unit)} for m, v in s.items()]}


def mrr_bridge(month: str, breakdown: str | None = None) -> dict:
    """Split one month's MRR change into new, expansion, contraction and churned MRR. breakdown: 'plan' or 'channel'."""
    if (e := _check_month(month)):
        return e
    d = data()
    out = {"month": month, "unit": "usd", "total": {k: _r(v, "usd") for k, v in M.mrr_bridge(d, month).items()}}
    if breakdown in ("plan", "channel"):
        keys = M.PLANS if breakdown == "plan" else M.CHANNELS
        out["by_" + breakdown] = {k: {x: _r(v, "usd") for x, v in M.mrr_bridge(d, month, **{breakdown: k}).items()}
                                  for k in keys}
    elif breakdown:
        return {"error": "breakdown must be 'plan' or 'channel'"}
    return out


def account_movers(month: str, movement: str = "expansion", n: int = 10) -> dict:
    """Accounts with the biggest MRR movement in a month. movement: new, expansion, contraction or churned."""
    if (e := _check_month(month)):
        return e
    if movement not in ("new", "expansion", "contraction", "churned"):
        return {"error": "movement must be new, expansion, contraction or churned"}
    d = data()
    prev_m = d.all_months[d.all_months.index(month) - 1]
    prev = d.subs[d.subs.month == prev_m].set_index("account_id").mrr
    cur = d.subs[d.subs.month == month].set_index("account_id").mrr
    ids = prev.index.union(cur.index)
    p, c = prev.reindex(ids, fill_value=0), cur.reindex(ids, fill_value=0)
    ch = c - p
    mask = {"new": (p == 0) & (c > 0), "expansion": (p > 0) & (c > p),
            "contraction": (c > 0) & (c < p), "churned": (p > 0) & (c == 0)}[movement]
    sel = ch[mask].abs().sort_values(ascending=False)
    acc = d.accounts.set_index("account_id")
    top = [{"account_id": a, "name": acc.at[a, "name"], "plan": acc.at[a, "plan"], "channel": acc.at[a, "channel"],
            "mrr_before": _r(p[a], "usd"), "mrr_after": _r(c[a], "usd"), "change": _r(ch[a], "usd")}
           for a in sel.index[: max(1, min(int(n), 25))]]
    by_plan = acc.loc[sel.index, "plan"].value_counts().to_dict() if len(sel) else {}
    return {"month": month, "movement": movement, "unit": "usd", "accounts_count": int(mask.sum()),
            "total_change": _r(ch[mask].sum(), "usd"), "count_by_plan": by_plan, "top": top}


def compare_periods(metric: str, period_a_start: str, period_a_end: str,
                    period_b_start: str, period_b_end: str, breakdown: str | None = None) -> dict:
    """Average of a metric over period A vs period B, optionally split by 'plan' or 'channel'."""
    if (e := _check_metric(metric)):
        return e
    for m in (period_a_start, period_a_end, period_b_start, period_b_end):
        if (e := _check_month(m)):
            return e
    d = data()
    unit = M.METRICS[metric][1]

    def avg(**kw):
        s = M.series(d, metric, **kw)
        a = s[(s.index >= period_a_start) & (s.index <= period_a_end)].mean()
        b = s[(s.index >= period_b_start) & (s.index <= period_b_end)].mean()
        return {"period_a_avg": _r(a, unit), "period_b_avg": _r(b, unit),
                "change": _r(b - a, unit), "ratio_b_to_a": _r(b / a, "pct") if a else None}

    out = {"metric": metric, "unit": unit, "period_a": [period_a_start, period_a_end],
           "period_b": [period_b_start, period_b_end], "total": avg()}
    if breakdown:
        if breakdown not in M.METRICS[metric][3]:
            return {"error": f"{metric} has no {breakdown} breakdown"}
        keys = M.PLANS if breakdown == "plan" else M.CHANNELS
        out["by_" + breakdown] = {k: avg(**{breakdown: k}) for k in keys}
    return out


def find_anomalies(z_threshold: float = 2.0) -> dict:
    """Months where a metric, an MRR bridge component, churn by plan or an expense line is unusual
    (|z-score| vs the other months >= z_threshold). Good first step when asked what changed."""
    d = data()
    series = {k: M.series(d, k) for k in M.METRICS}
    bridges = {m: M.mrr_bridge(d, m) for m in d.months}
    for comp in ("new", "expansion", "contraction", "churned"):
        series[f"mrr_bridge.{comp}"] = M.pd.Series({m: b[comp] for m, b in bridges.items()})
    for p in M.PLANS:
        series[f"logo_churn.plan={p}"] = M.series(d, "logo_churn", plan=p)
    for cat, g in d.expenses.groupby("category"):
        series[f"expense.{cat}"] = g.set_index("month").amount.reindex(d.months).astype(float)
    flags = []
    unit_of = lambda v: "pct" if abs(v) < 5 else "usd"
    for name, s in series.items():
        s = s.dropna()
        for i, (m, v) in enumerate(s.items()):
            # 1) unusual vs all other months (spikes); 2) unusual vs the months before it (step changes)
            for kind, base in (("spike", s.drop(m)), ("step_change", s.iloc[:i] if i >= 4 else None)):
                if base is None or len(base) < 3:
                    continue
                mean, sd = base.mean(), base.std()
                if sd != sd:
                    continue
                if sd < 1e-9 * max(1, abs(mean)):
                    sd = max(abs(mean) * 0.01, 1e-9)       # flat history: treat a 1% move as one sd
                z = (v - mean) / sd
                rel = abs(v - mean) / abs(mean) if mean else 1
                if abs(z) >= z_threshold and (kind == "spike" or rel >= 0.15):
                    if kind == "step_change" and any(f["series"] == name and f["kind"] == "step_change" for f in flags):
                        continue                          # report only the first month of a level shift
                    flags.append({"series": name, "month": m, "kind": kind, "value": _r(v, unit_of(v)),
                                  "baseline": _r(mean, unit_of(v)), "z": round(float(max(min(z, 99), -99)), 1)})
    flags.sort(key=lambda f: -abs(f["z"]))
    return {"z_threshold": z_threshold, "count": len(flags), "anomalies": flags[:30]}


def runway_projection(monthly_spend_change: float = 0.0, mrr_growth_rate: float | None = None) -> dict:
    """Project cash and runway from the latest month. monthly_spend_change: extra (or negative) spend per month in USD.
    mrr_growth_rate: monthly MRR growth to assume (default: average of the last 3 months)."""
    d = data()
    last = d.months[-1]
    cash = float(M.cash_balance(d)[last])
    mrr = float(M.mrr(d)[last])
    spend = float(M.net_burn(d)[last]) + mrr + float(monthly_spend_change)
    g = float(M.mom_growth(d).iloc[-3:].mean()) if mrr_growth_rate is None else float(mrr_growth_rate)
    months = 0
    while cash > 0 and months < 120:
        mrr *= 1 + g
        cash -= spend - mrr
        months += 1
        if spend - mrr <= 0:
            return {"from_month": last, "assumed_mrr_growth": round(g, 4), "monthly_spend_change": monthly_spend_change,
                    "result": f"cash-flow positive after {months} months", "runway_months": None}
    return {"from_month": last, "starting_cash": _r(float(M.cash_balance(d)[last]), "usd"),
            "assumed_mrr_growth": round(g, 4), "monthly_spend_change": monthly_spend_change,
            "runway_months": months, "static_runway_months": _r(float(M.runway(d)[last]), "months")}


TOOLS = [list_metrics, get_metric, mrr_bridge, account_movers, compare_periods, find_anomalies, runway_projection]
