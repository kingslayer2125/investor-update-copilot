"""Generate 12 months of synthetic SaaS data for Fieldwise (fictional).

Fieldwise sells scheduling and dispatch software to field-service businesses
(HVAC, plumbing, electrical). Customers pay a monthly subscription by plan.

Run:  python data/generate_data.py
The seed is fixed, so the output is identical on every run.

Three stories are planted in the data. They are described in docs/answer_key.md,
which the app and the agent never read.
"""
import csv
import json
import random
from pathlib import Path

SEED = 7
OUT = Path(__file__).parent
OPEN = "2025-11"                      # opening snapshot month
MONTHS = [f"2025-12"] + [f"2026-{m:02d}" for m in range(1, 12)]   # Dec 2025 .. Nov 2026

PLANS = {"starter": 149, "growth": 399, "pro": 899}
CHURN = {"starter": 0.030, "growth": 0.018, "pro": 0.010}
CHANNELS = {
    #             spend/mo, trials/mo (mean), trial->paid, plan mix (starter, growth, pro)
    "organic":     (0,      55, 0.16, (0.60, 0.32, 0.08)),
    "paid_search": (38_000, 70, 0.12, (0.62, 0.30, 0.08)),
    "partners":    (12_000, 20, 0.22, (0.35, 0.45, 0.20)),
    "outbound":    (25_000, 12, 0.25, (0.15, 0.45, 0.40)),
}
OPENING_CASH = 6_400_000
PAYROLL = 265_000
OTHER_OPEX = 58_000

TRADES = ["Heating & Cooling", "Plumbing", "Electrical", "HVAC Services", "Home Services",
          "Air Systems", "Drain Co", "Mechanical", "Climate Control", "Pipe & Boiler"]
PLACES = ["Northside", "Riverbend", "Oakridge", "Summit", "Harbor", "Pinecrest", "Lakeview",
          "Redstone", "Maple", "Eastgate", "Westfield", "Sterling", "Bluewater", "Granite",
          "Cedar", "Ironwood", "Silverline", "Brookside", "Hilltop", "Fairview"]


def prev_month(m):
    y, mo = map(int, m.split("-"))
    return f"{y - 1}-12" if mo == 1 else f"{y}-{mo - 1:02d}"


def main():
    rng = random.Random(SEED)
    names = set()

    def new_name():
        base = f"{rng.choice(PLACES)} {rng.choice(TRADES)}"
        n, k = base, 2
        while n in names:
            n, k = f"{base} {k}", k + 1
        names.add(n)
        return n

    accounts = {}          # id -> dict
    accounts_pending = []
    mrr = {}               # id -> current MRR (0 if churned)
    rows = []              # subscriptions_monthly
    marketing = []
    expenses = []

    def add_account(month, channel, plan):
        aid = f"A{len(accounts) + 1:04d}"
        accounts[aid] = dict(account_id=aid, name=new_name(), channel=channel, plan=plan,
                             signup_month=month, churn_month="")
        mrr[aid] = PLANS[plan]
        return aid

    # Opening book: 430 accounts
    for _ in range(430):
        ch = rng.choices(list(CHANNELS), weights=[40, 35, 15, 10])[0]
        plan = rng.choices(list(PLANS), weights=CHANNELS[ch][3])[0]
        aid = add_account(OPEN, ch, plan)
        mrr[aid] = round(PLANS[plan] * rng.uniform(1.0, 1.6))
    for aid, a in accounts.items():
        rows.append(dict(month=OPEN, account_id=aid, plan=a["plan"], mrr=mrr[aid]))

    # Trials from the opening month that convert in the first month
    for ch, (spend, trials_mean, conv, mix) in CHANNELS.items():
        for _ in range(round(trials_mean * conv)):
            pending_init = (ch, rng.choices(list(PLANS), weights=mix)[0])
            accounts_pending.append(pending_init)

    addon = set()
    cash = OPENING_CASH
    pending = accounts_pending  # trials converting next month: (channel, plan)
    for m in MONTHS:
        # 1. Existing accounts: churn, expansion, contraction
        for aid, a in accounts.items():
            if mrr[aid] == 0 or a["signup_month"] == m:
                continue
            p = CHURN[a["plan"]]
            # Story 2: July outage -> starter churn x3 in Aug, x2 in Sep
            if a["plan"] == "starter" and m == "2026-08":
                p *= 3.0
            if a["plan"] == "starter" and m == "2026-09":
                p *= 2.0
            if rng.random() < p:
                mrr[aid] = 0
                a["churn_month"] = m
                continue
            r = rng.random()
            if r < 0.035:                                   # organic seat expansion
                mrr[aid] = round(mrr[aid] * rng.uniform(1.08, 1.25))
            elif r < 0.050:                                 # contraction
                mrr[aid] = round(mrr[aid] * rng.uniform(0.75, 0.92))
            # Story 1: Dispatch AI add-on launched May 2026 for growth/pro
            if m in ("2026-05", "2026-06", "2026-07") and a["plan"] in ("growth", "pro") and aid not in addon:
                if rng.random() < 0.14:
                    addon.add(aid)
                    mrr[aid] += 120 if a["plan"] == "growth" else 250

        # 2. New customers from last month's trials
        for ch, plan in pending:
            add_account(m, ch, plan)
        pending = []

        # 3. This month's marketing and trials
        mkt_total = 0
        for ch, (spend, trials_mean, conv, mix) in CHANNELS.items():
            s = round(spend * rng.uniform(0.95, 1.05)) if spend else 0
            t = max(0, round(rng.gauss(trials_mean, trials_mean ** 0.5)))
            paid = sum(1 for _ in range(t) if rng.random() < conv)
            for _ in range(paid):
                pending.append((ch, rng.choices(list(PLANS), weights=mix)[0]))
            marketing.append(dict(month=m, channel=ch, spend=s, trials=t, conversions=paid))
            mkt_total += s

        for aid, a in accounts.items():
            if mrr[aid] > 0:
                rows.append(dict(month=m, account_id=aid, plan=a["plan"], mrr=mrr[aid]))
        month_mrr = sum(v for v in mrr.values())

        # 4. Expenses. Story 3: engineering hiring push from Sep 2026
        payroll = PAYROLL + (95_000 if m >= "2026-09" else 0)
        exp = [
            ("hosting", "cogs", round(0.07 * month_mrr + 9_000)),
            ("customer_support", "cogs", round(0.08 * month_mrr + 6_000)),
            ("payroll", "opex", payroll),
            ("marketing", "opex", mkt_total),
            ("other_opex", "opex", round(OTHER_OPEX * rng.uniform(0.97, 1.03))),
        ]
        for cat, kind, amt in exp:
            expenses.append(dict(month=m, category=cat, type=kind, amount=amt))
        cash += month_mrr - sum(e[2] for e in exp)

    def write(name, data):
        with open(OUT / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(data)

    write("accounts.csv", list(accounts.values()))
    write("subscriptions_monthly.csv", rows)
    write("marketing.csv", marketing)
    write("expenses.csv", expenses)
    (OUT / "company.json").write_text(json.dumps({
        "name": "Fieldwise",
        "description": "Scheduling and dispatch software for field-service businesses (fictional)",
        "currency": "USD",
        "opening_month": OPEN,
        "opening_cash": OPENING_CASH,
        "months": MONTHS,
    }, indent=2))
    print(f"accounts={len(accounts)} subscription rows={len(rows)} closing cash={cash:,.0f}")


if __name__ == "__main__":
    main()
