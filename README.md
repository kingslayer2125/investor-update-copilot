# Investor Update Copilot

A Streamlit dashboard of 10 core SaaS metrics, plus a Claude agent that investigates what changed and drafts the monthly investor update.

The company is **Fieldwise**, a fictional SaaS selling scheduling and dispatch software to field-service businesses (HVAC, plumbing, electrical). The data is 12 months of synthetic history (Dec 2025 to Nov 2026) with **three planted stories**. The agent has to find them from the data alone, through read-only tools, without seeing the answer.

![Overview](docs/overview.png)

## The problem

Every month, founders write an update for their investors: what grew, what broke, how much cash is left, and what they need. Writing it means digging through dashboards to find the real story behind the numbers, which takes hours and is easy to get wrong. This project gives the founder a dashboard for the numbers and an AI analyst that does the digging, with every number traceable to its source.

## How it fits together

```
data/generate_data.py ──writes──▶ data/*.csv, company.json
                                       │
                                  metrics.py        one function per metric + a METRICS registry
                                  │         │
                              app.py      tools.py   7 read-only tools, compact JSON with units
                        (dashboard)         │
                                        agent.py     LangGraph ReAct agent (Claude), 15-call cap, trace
                                            │
                                        prompts.py   rules + investor update task
```

- **`metrics.py` is the single source of numbers.** The dashboard and the agent's tools both call it, so they can never disagree. Tests check it against a hand-built example and an independent pandas calculation.
- **The agent never sees raw data.** It can only call 7 tools. That stops it from inventing or miscalculating numbers.
- **It reasons in a loop (ReAct):** think → call a tool → read the result → think again, until it can answer. A budget of **15 tool calls** per request stops runaway loops.
- **Every answer shows an agent trace:** each tool call, its arguments and its result, so any number can be checked.

## The 10 metrics

| Area | Metric | Meaning |
| --- | --- | --- |
| Growth | MRR | Monthly recurring revenue |
| Growth | MoM growth | Month-on-month MRR growth |
| Growth | Net new MRR | New + expansion − contraction − churned MRR (the MRR bridge) |
| Acquisition | Trial-to-paid | Share of trials that became paying customers |
| Acquisition | CAC | Marketing spend per new customer (blended or by channel) |
| Retention | Logo churn | Share of customers lost in the month |
| Retention | NRR | Monthly net revenue retention from existing customers |
| Unit economics | Gross margin | Revenue minus hosting and support costs |
| Unit economics | CAC payback | Months of gross profit needed to earn back CAC |
| Cash | Burn and runway | Net cash out per month, and months of cash left |

Exact formulas are in `metrics.py`.

## The 7 tools

| Tool | What it does |
| --- | --- |
| `list_metrics` | What metrics, months, plans and channels exist |
| `get_metric` | A metric's monthly values, optionally for one plan or channel |
| `mrr_bridge` | Splits a month's MRR change into new, expansion, contraction and churned, optionally by plan or channel |
| `account_movers` | The accounts behind a movement (e.g. who churned in August) |
| `compare_periods` | Average of a metric in period A vs period B, optionally by plan or channel |
| `find_anomalies` | Spikes and step changes across metrics, MRR components, churn by plan and cost lines |
| `runway_projection` | Runway under a scenario (spend change, growth rate) |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # Windows: copy .env.example .env  — then add your ANTHROPIC_API_KEY
python data/generate_data.py                          # optional: regenerates identical CSVs
pytest                                                # metric, story and agent tests
streamlit run app.py
```

The Overview and Metrics tabs work without an API key. **Ask the analyst** and **Draft investor update** need `ANTHROPIC_API_KEY`. The model comes from `LLM_MODEL` (default `claude-sonnet-5-5`).

Try asking: *"Why did MRR growth slow in August?"*, *"What drove expansion in May?"*, *"How long is our runway if we pause hiring?"*

**No API key?** On the **Ask the analyst** tab, click **Run tool demo**. It calls the agent's real tools in a fixed order, without the AI, and shows a plain-English finding for each step, so you can see how the three stories are found.

![Tool demo](docs/tool-demo.png)

## Tests

| File | What it checks |
| --- | --- |
| `tests/test_metrics.py` | Every metric on a 4-account example with known answers; the MRR bridge sums exactly every month; independent pandas check of churn; sanity ranges |
| `tests/test_agent_tools.py` | Each planted story can be found through the tools alone; tools return plain JSON with units; the answer key is never read; the ReAct loop runs end to end with a scripted model; the 15-call budget holds |

The agent tests use a scripted stand-in for Claude, so they run without an API key.

## The planted stories

They are written down in `docs/answer_key.md` so you can check the agent's conclusions. No code reads that file, and a test enforces it.

## Author

Built by Poushik J. Inspired by open-source startup-metrics agent examples; the code, metrics, tools and dataset here are original.

## License

MIT
