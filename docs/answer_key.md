# Answer key: the three planted stories

> The app and the agent never read this file. `tests/test_agent_tools.py` checks that no code path opens it.

Fieldwise is a fictional scheduling and dispatch SaaS for field-service businesses. Data: opening snapshot Nov 2025, then Dec 2025 to Nov 2026 (seed 7).

| Story | When | Metrics it moves | One-line truth |
| --- | --- | --- | --- |
| 1. Dispatch AI add-on launch | May to Jul 2026 | Expansion MRR, NRR, MoM growth | Growth and Pro customers bought a new add-on (+$120 / +$250 a month); expansion MRR ran ~$5-7k a month vs ~$1.3k before (about 5x) and monthly NRR went above 100% in May and June |
| 2. July outage | Aug to Sep 2026 | Logo churn (Starter), churned MRR, NRR | After a July outage, Starter logo churn rose to ~9% in August and ~7.5% in September vs ~3% before; Growth and Pro were barely affected |
| 3. Engineering hiring push | From Sep 2026 | Net burn, runway | Six engineers hired (+$95k payroll a month); net burn jumped from ~$195-205k to ~$287k a month and runway fell from ~22 to ~14 months |

## What the agent should conclude

1. The May-July growth came mostly from existing Growth/Pro accounts expanding, not from new customers: a new product or add-on, not a price rise or a sales push.
2. The August churn spike is concentrated in the Starter plan; Growth and Pro churn stayed normal. Investigate what hit small customers (service quality or reliability).
3. The September burn increase is a step change in operating costs (payroll), not marketing or COGS. Runway is now ~13 months, so fundraising or a hiring pause should be discussed.
