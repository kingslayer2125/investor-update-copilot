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


with tab_ask:
    if not has_key:
        st.info("Set ANTHROPIC_API_KEY (for example in a .env file) to use the analyst.")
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
