<div align="center">

# ◐ cashpilot

**Know the week your cash runs short, before it happens.**
Drop in a bank export and an invoice list. Get a 13-week cash forecast with a calibrated range, the exact danger week, which customers are starving your cash, the subscriptions you're double-paying for, and live what-if levers.

![Python](https://img.shields.io/badge/python-3.10%2B-22d3ee?style=flat-square)
![Monte Carlo](https://img.shields.io/badge/engine-Monte%20Carlo-a78bfa?style=flat-square)
![scikit-learn](https://img.shields.io/badge/ML-scikit--learn-f472b6?style=flat-square)
![Backtested](https://img.shields.io/badge/backtested-leave--one--out-34d399?style=flat-square)
[![CI](https://github.com/okadabrannon/cashpilot/actions/workflows/ci.yml/badge.svg)](https://github.com/okadabrannon/cashpilot/actions/workflows/ci.yml)

### [▶ Open the live report and drag the what-if sliders](https://okadabrannon.github.io/cashpilot/)

<a href="https://okadabrannon.github.io/cashpilot/"><img src="docs/preview.svg" alt="cashpilot report" width="960"></a>

</div>

---

## The problem

Most small and mid-size businesses run cash from a bank balance and a gut feeling. The usual "forecast" is a spreadsheet that takes the last few months' average and draws a straight line. That line misses exactly what sinks companies: a payroll, a tax payment and a rent check landing in the same week while the biggest customer quietly pays 30 days late.

`cashpilot` models every cash flow the way it actually behaves, simulates thousands of possible next quarters, and tells you how likely you are to cross the line you care about.

## How it works

| Flow | How it's forecast |
|---|---|
| **Customer receipts** | Invoice by invoice. Each open invoice is paid on a date drawn from *that customer's own* payment history, conditioned on how old the invoice already is. Invoices not issued yet follow the customer's run rate and seasonality, then the same payment clock. |
| **Payroll, rent, loans, SaaS, insurance** | Detected automatically from the bank feed (weekly, biweekly, monthly, quarterly, annual) and placed on their real calendar dates, rolled past weekends. |
| **Taxes** | Estimated payments land on the IRS due dates (Jan 15, Apr 15, Jun 15, Sep 15). |
| **Everything else** | Card sales, suppliers, ads: a 26-week run rate × last year's seasonal shape × noise drawn in 4-week blocks from recent history. Draws are shared across categories so related flows (sales and supplier spend) move together. |
| **Categories** | Transparent keyword rules first; a character n-gram logistic regression classifies the rest, with a confidence score per transaction. |

**4,000 simulated quarters** produce a median path, an 80% range, and the probability of dropping below your cash floor in every week.

### Honest accuracy

The forecast is re-run as if it were made 13 to 39 weeks ago and scored against what really happened. The band width is then calibrated so ~80% of past actuals fall inside it. The coverage you see is scored **leave-one-out**: each back-dated forecast is judged with a calibration fitted on the *other* forecasts, never on itself.

## Results on the sample data

A fictional wholesale distributor: 30 months of bank activity (2,666 transactions) and 958 invoices across 12 customers.

```
cashpilot · 13-week cash forecast · 4,000 simulated futures

  Cash today          $      61,405
  Low point (median)  $      58,422  week of 2027-01-08
  Chance below floor           78%  floor $50,000
  Cash in 13 weeks    $     239,758  80% range $132,598 – $337,566
  Backtest accuracy          82.4%  vs 67.0% run-rate · 79% inside 80% range
  Money found         $      17,162  per year in subscription leads
```

- **47% less error** than the trailing run-rate baseline across 7 back-dated forecasts.
- The squeeze is real: payroll, the Jan 15 estimated tax and a supplier run stack up in early January, before Q1 collections lift cash back above $200k.
- Keystone Distributors pays **31 days past terms** on average; late payers carry about **$88k** of cash that should already be in the bank.
- 6 subscription leads: two CRMs (Salesforce + HubSpot), three storage tools, overlapping chat and video tools, and a 34% HubSpot price increase.

## The report

One self-contained HTML file (no server, no external libraries) plus an Excel workbook:

- **KPI tiles**: cash today, low point, breach probability, 13-week outlook, backtest accuracy, money found
- **Forecast chart**: 26 weeks of actuals, then the median path with an 80% band. The line shifts from green to amber to coral as it nears your floor.
- **What-if levers**: a customer pays N days later, a collections push, a new hire, ad spend ±50%, a one-time purchase in any week. The chart, low point, breach risk and danger week recompute instantly.
- **13-week cash bridge**: opening cash → every inflow and outflow category → ending cash
- **Week-by-week table** with a risk heat column
- **Who pays slowly**: terms vs actual days to pay, open and overdue balances
- **Recurring payments**: cadence, annual cost, and price-increase / overlap / stopped flags
- **Backtest panel**: every back-dated forecast against the baseline

## Quick start

```bash
pip install git+https://github.com/okadabrannon/cashpilot
python scripts/generate_sample_data.py          # or use your own exports
cashpilot sample_data/bank_transactions.csv --invoices sample_data/invoices.csv --floor 50000
```

Outputs `reports/cash_forecast.html` and `reports/cash_forecast.xlsx`.

### Your data

| File | Columns | Notes |
|---|---|---|
| Bank export | `date`, `description`, `amount` (or `debit` / `credit`), optional `balance` | Common bank and QuickBooks/Xero header names are recognized. Without a balance column, pass `--opening-balance`. |
| Invoices (optional) | `customer`, `invoice_date`, `due_date`, `amount`, `paid_date` | Blank `paid_date` = still open. Without it, receipts are forecast from the bank feed alone. |

About 18 months of history gives the best seasonality; 26 weeks is the minimum for a backtest.

```python
from cashpilot import run
res = run("bank.csv", "invoices.csv", floor=75_000)
res.summary["breach_prob"], res.summary["low_week"]
```

## Project layout

```
src/cashpilot/
  categorize.py   rules + char n-gram classifier
  recurring.py    cadence detection, scheduling, price creep, tool overlap
  forecast.py     Monte Carlo engine: receivables, recurring, taxes, seasonal bootstrap
  engine.py       loading, backtest + band calibration, savings leads, summary
  report.py       interactive HTML report and Excel export
  cli.py
tests/            8 tests: categorization, cadence, seasonality, simulation, end-to-end
```

---

<div align="center">

Built by **Brannon Okada** · [Blue Peak Intelligence](https://github.com/okadabrannon)
Need this run on your own numbers? I deliver it as a service. Reach out on Upwork.

</div>
