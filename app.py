"""Streamlit dashboard + Claude analyst for Fieldwise.

Run: streamlit run app.py
The dashboard works without an API key. The two agent tabs need ANTHROPIC_API_KEY.
"""
import json
import os

import pandas as pd
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import metrics as M

st.set_page_config(page_title="Investor Update Copilot", layout="wide")
d = M.load()
months = d.months
last, prev = months[-1], months[-2]

FMT = {
    "usd": lambda v: f"{'-' if v < 0 else ''}${abs(v):,.0f}",
    "pct": lambda v: f"{v * 100:.1f}%",
    "months": lambda v: f"{v:.1f} mo",
}

LABELS = {"mrr": "MRR", "mom_growth": "MoM growth", "nrr": "NRR (monthly)", "logo_churn": "Logo churn",
          "gross_margin": "Gross margin", "cac": "CAC (blended)", "cac_payback": "CAC payback",
          "net_burn": "Net burn", "runway": "Runway", "trial_to_paid": "Trial-to-paid", "net_new_mrr": "Net new MRR"}

st.title(f"{d.company['name']}: Investor Update Copilot")
st.caption(f"{d.company['description']}. Synthetic data, {months[0]} to {last}.")

tab_overview, tab_metrics, tab_ask, tab_update = st.tabs(
    ["Overview", "Metrics", "Ask the analyst", "Draft investor update"])

# ---------- Overview ----------
with tab_overview:
    st.subheader(f"Latest month: {last}")
    cards = ["mrr", "mom_growth", "nrr", "logo_churn", "gross_margin", "cac", "cac_payback", "net_burn", "runway"]
    cols = st.columns(5)
    for i, name in enumerate(cards):
        fn, unit, desc, _ = M.METRICS[name]
        s = M.series(d, name)
        delta = s[last] - s[prev]
        lower_is_better = name in ("logo_churn", "cac", "cac_payback", "net_burn")
        cols[i % 5].metric(LABELS[name], FMT[unit](s[last]),
                           FMT[unit](delta) if unit != "pct" else f"{delta * 100:+.1f} pts",
                           delta_color="inverse" if lower_is_better else "normal", help=fn.__doc__)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**MRR**")
        st.line_chart(M.series(d, "mrr"))
    with c2:
        st.markdown("**MRR bridge by month**")
        br = pd.DataFrame({m: M.mrr_bridge(d, m) for m in months}).T
        br["contraction"] *= -1
        br["churned"] *= -1
        st.bar_chart(br[["new", "expansion", "contraction", "churned"]])
    c3, c4 = st.columns(2)
    with c3:
        st.markdown("**Logo churn by plan**")
        st.line_chart(pd.DataFrame({p: M.series(d, "logo_churn", plan=p) for p in M.PLANS}))
    with c4:
        st.markdown("**Net burn and runway**")
        st.line_chart(pd.DataFrame({"net burn ($k)": M.series(d, "net_burn") / 1000,
                                    "runway (months)": M.series(d, "runway")}))

# ---------- Metrics explorer ----------
with tab_metrics:
    name = st.selectbox("Metric", list(M.METRICS), format_func=lambda k: f"{k}: {M.METRICS[k][2]}")
    fn, unit, desc, allowed = M.METRICS[name]
    st.caption(fn.__doc__)
    by = st.radio("Break down by", ["none"] + allowed, horizontal=True)
    if by == "none":
        df = pd.DataFrame({name: M.series(d, name)})
    else:
        keys = M.PLANS if by == "plan" else M.CHANNELS
        df = pd.DataFrame({k: M.series(d, name, **{by: k}) for k in keys})
    st.line_chart(df)
    st.dataframe(df.map(lambda v: FMT[unit](v) if pd.notna(v) else "-"), use_container_width=True)

# ---------- Agent tabs ----------
has_key = bool(os.getenv("ANTHROPIC_API_KEY"))


def show_trace(trace):
    with st.expander(f"Agent trace: {len(trace)} tool calls"):
        for i, step in enumerate(trace, 1):
            st.markdown(f"**{i}. `{step['tool']}`** `{json.dumps(step['args'])}`")
            st.code(step["result"][:1500], language="json")


DEMO_STEPS = [
    ("What changed? Scan every metric for unusual months", "find_anomalies", {}),
    ("Story 1: was May's growth from new customers or existing ones?", "mrr_bridge", {"month": "2026-05", "breakdown": "plan"}),
    ("Story 1: NRR before vs during the add-on launch", "compare_periods",
     {"metric": "nrr", "period_a_start": "2025-12", "period_a_end": "2026-04", "period_b_start": "2026-05", "period_b_end": "2026-06"}),
    ("Story 2: is August's churn spike concentrated in one plan?", "compare_periods",
     {"metric": "logo_churn", "period_a_start": "2025-12", "period_a_end": "2026-07", "period_b_start": "2026-08",
      "period_b_end": "2026-08", "breakdown": "plan"}),
    ("Story 2: which customers left in August?", "account_movers", {"month": "2026-08", "movement": "churned", "n": 5}),
    ("Story 3: what happened to runway when costs jumped?", "get_metric", {"metric": "runway", "start_month": "2026-07", "end_month": "2026-10"}),
    ("Story 3: runway if the extra hiring cost were paused", "runway_projection", {"monthly_spend_change": -95000}),
]


def tool_demo():
    """Runs the agent's real tools in a fixed order, with no AI. Shows what the agent works with."""
    import tools as T
    st.caption("Scripted demo: these are the agent's real tools and real outputs, called in a fixed order "
               "without the AI. With an API key, Claude decides these steps itself.")
    for i, (why, name, args) in enumerate(DEMO_STEPS, 1):
        out = getattr(T, name)(**args)
        st.markdown(f"**{i}. {why}**  \n`{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})`")
        if name == "find_anomalies":
            out = {**out, "anomalies": out["anomalies"][:6]}
        st.success(_finding(name, out))
        st.json(out, expanded=False)


def _finding(name, o):
    """One plain-English line per demo step, computed from the tool output."""
    pct = lambda v: f"{v * 100:.1f}%"
    if name == "find_anomalies":
        return "Most unusual: " + "; ".join(f"{a['series']} in {a['month']}" for a in o["anomalies"][:4])
    if name == "mrr_bridge":
        t = o["total"]
        return (f"May: new ${t['new']:,.0f}, expansion ${t['expansion']:,.0f}, churned ${t['churned']:,.0f}. "
                f"Expansion by plan: " + ", ".join(f"{p} ${v['expansion']:,.0f}" for p, v in o["by_plan"].items()))
    if name == "compare_periods" and "by_plan" in o:
        return "Churn, normal months vs August: " + ", ".join(
            f"{p} {pct(v['period_a_avg'])} → {pct(v['period_b_avg'])}" for p, v in o["by_plan"].items())
    if name == "compare_periods":
        return f"NRR averaged {pct(o['total']['period_a_avg'])} before vs {pct(o['total']['period_b_avg'])} during the launch."
    if name == "account_movers":
        return f"{o['accounts_count']} customers left (${-o['total_change']:,.0f} MRR). By plan: {o['count_by_plan']}"
    if name == "get_metric":
        return "Runway: " + ", ".join(f"{v['month']} {v['value']:.1f} months" for v in o["values"])
    if name == "runway_projection":
        return ("Pausing the extra cost: " + (f"{o['runway_months']} months of runway" if o.get("runway_months")
                else str(o.get("result"))))
    return ""


with tab_ask:
    if not has_key:
        st.info("Set ANTHROPIC_API_KEY (for example in a .env file) to use the analyst.")
        if st.button("Run tool demo (no API key needed)"):
            tool_demo()
    else:
        import agent as A
        if "thread" not in st.session_state:
            st.session_state.thread = A.new_thread_id()
            st.session_state.agent = A.build_agent()
            st.session_state.chat = []
        for q, a, tr in st.session_state.chat:
            st.chat_message("user").write(q)
            with st.chat_message("assistant"):
                st.markdown(a)
                show_trace(tr)
        q = st.chat_input("e.g. Why did MRR growth slow in August?")
        if q:
            st.chat_message("user").write(q)
            with st.chat_message("assistant"), st.spinner("Investigating..."):
                a, tr = A.run_agent(q, st.session_state.thread, st.session_state.agent)
                st.markdown(a)
                show_trace(tr)
            st.session_state.chat.append((q, a, tr))

with tab_update:
    if not has_key:
        st.info("Set ANTHROPIC_API_KEY to draft the investor update.")
    else:
        import agent as A
        month = st.selectbox("Month", months[::-1])
        if st.button("Draft update", type="primary"):
            with st.spinner("Investigating the numbers and drafting..."):
                text, tr = A.investor_update(month)
            st.markdown(text)
            st.download_button("Download as Markdown", text, file_name=f"investor-update-{month}.md")
            show_trace(tr)
