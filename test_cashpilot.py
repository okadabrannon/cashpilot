import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cashpilot.categorize import categorize
from cashpilot.engine import load_transactions, run
from cashpilot.forecast import H, customer_behavior, seasonal_index, simulate
from cashpilot.recurring import detect, merchant_key, schedule

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def sample():
    if not (ROOT / "sample_data" / "bank_transactions.csv").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_sample_data.py")], check=True)
    return ROOT / "sample_data" / "bank_transactions.csv", ROOT / "sample_data" / "invoices.csv"


def _tx(rows):
    df = pd.DataFrame(rows, columns=["date", "description", "amount"])
    df["date"] = pd.to_datetime(df.date)
    df["balance"] = 10_000 + df.amount.cumsum()
    return df


def test_rules_then_model():
    rows = [("2026-01-0%d" % (i % 9 + 1), d, a) for i, (d, a) in enumerate(
        [("CARD PURCHASE SLACK TECHNOLOGIES RECURRING", -400), ("CARD PURCHASE ZOOM.US RECURRING", -300),
         ("GUSTO PAYROLL NET PAY", -9000), ("ACH DEPOSIT ACME REMIT", 5000), ("STRIPE TRANSFER PAYOUT", 800)] * 4
        + [("CARD PURCHASE NOTION LABS RECURRING", -96)])]
    out = categorize(_tx(rows))
    assert (out[out.description.str.contains("SLACK")].source == "rule").all()
    notion = out[out.description.str.contains("NOTION")].iloc[0]
    assert notion.source == "model" and notion.category == "Software & SaaS"


def test_recurring_cadence_price_and_overlap():
    days = pd.date_range("2025-01-03", periods=12, freq="MS") + pd.Timedelta(days=2)
    rows = [(d, "CARD PURCHASE HUBSPOT INC RECURRING", -800 if i < 8 else -1000) for i, d in enumerate(days)]
    rows += [(d, "CARD PURCHASE SALESFORCE.COM RECURRING", -1200) for d in days]
    rows += [(d, "GUSTO PAYROLL NET PAY", -20_000) for d in pd.date_range("2025-01-03", periods=27, freq="14D")]
    tx = categorize(_tx(sorted(rows)))
    s = detect(tx, tx.date.max()).set_index("key")
    assert s.loc["GUSTO PAYROLL NET PAY", "cadence"] == "biweekly"
    assert s.loc["HUBSPOT", "cadence"] == "monthly"
    assert any(f.startswith("price up 25%") for f in s.loc["HUBSPOT", "flags"])
    assert any("overlaps" in f for f in s.loc["SALESFORCE.COM", "flags"])
    fut = schedule(s.reset_index(), tx.date.max(), tx.date.max() + pd.Timedelta(weeks=13))
    assert (fut.key == "GUSTO PAYROLL NET PAY").sum() in (6, 7)
    assert fut.date.dt.weekday.max() < 5


def test_merchant_key_strips_noise():
    assert merchant_key("SBA LOAN PMT 4471") == merchant_key("SBA LOAN PMT 9902") == "SBA LOAN"


def test_seasonal_index_reads_last_year():
    weekly = np.r_[np.full(26, 10.0), np.full(H + 2, 20.0), np.full(52 - H - 2, 10.0)]
    idx = seasonal_index(weekly, True)
    assert np.allclose(idx[1:-1], 2.0) and seasonal_index(weekly, False).tolist() == [1.0] * H


def test_customer_behavior(sample):
    inv = pd.read_csv(sample[1], parse_dates=["invoice_date", "due_date", "paid_date"])
    cb = customer_behavior(inv, pd.Timestamp("2026-12-11")).set_index("customer")
    assert cb.loc["Keystone Distributors", "avg_days_late"] > cb.loc["Orchard Lane Goods", "avg_days_late"] + 20


def test_simulation_is_seeded_and_consistent(sample):
    tx = categorize(load_transactions(sample[0]))
    inv = pd.read_csv(sample[1], parse_dates=["invoice_date", "due_date", "paid_date"])
    a, b = (simulate(tx, inv, tx.date.max(), sims=300, seed=3) for _ in range(2))
    assert a.balance.shape == (300, H) and np.allclose(a.balance, b.balance)
    flows = sum(a.components.values())
    assert np.allclose(a.balance[:, -1], a.opening + flows.sum(1))
    p10, p50, p90 = a.quantiles()
    assert (p10 <= p50).all() and (p50 <= p90).all()


def test_end_to_end_beats_run_rate(sample, tmp_path):
    from cashpilot.report import render_html, write_excel
    res = run(sample[0], sample[1], sims=800)
    s = res.summary
    assert s["bt_accuracy"] > s["bt_naive_accuracy"]
    assert 0.6 <= s["bt_coverage"] <= 1.0 and 1.0 <= s["band_scale"] <= 3.0
    assert 0 <= s["breach_prob"] <= 1 and s["savings_annual"] > 0
    html = render_html(res, tmp_path / "r.html").read_text()
    assert "__DATA__" not in html and "What-if levers" in html
    assert write_excel(res, tmp_path / "r.xlsx").stat().st_size > 10_000


def test_debit_credit_columns(tmp_path):
    p = tmp_path / "bank.csv"
    p.write_text("Posted Date,Memo,Debit,Credit\n2026-01-02,RENT,1000,\n2026-01-03,DEPOSIT,,2500\n")
    tx = load_transactions(p, opening_balance=5000)
    assert tx.amount.tolist() == [-1000, 2500] and tx.balance.iloc[-1] == 6500
