"""Generate a realistic 30-month bank export and invoice ledger for a fictional wholesale business.

Writes sample_data/bank_transactions.csv and sample_data/invoices.csv.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

rng = np.random.default_rng(21)
END = pd.Timestamp("2026-12-11")
START = END - pd.Timedelta(days=912)
OUT = Path(__file__).resolve().parents[1] / "sample_data"

CUSTOMERS = [  # name, terms (days), mean days late, weekly invoice probability, mean invoice
    ("Harbor Retail Group", 30, 3, 0.85, 9_500),
    ("Summit Outfitters", 30, 19, 0.70, 7_800),
    ("Cedar & Pine Market", 45, 2, 0.55, 6_200),
    ("Bluewater Foods", 30, 27, 0.75, 8_900),
    ("Atlas Hardware", 30, 8, 0.60, 5_400),
    ("Riverbend Co-op", 15, 1, 0.80, 3_100),
    ("Keystone Distributors", 45, 33, 0.65, 11_200),
    ("Magnolia Home", 30, 5, 0.50, 4_300),
    ("Northline Sports", 30, 12, 0.55, 5_900),
    ("Granite Supply", 60, 4, 0.35, 9_800),
    ("Orchard Lane Goods", 30, 0, 0.60, 2_700),
    ("Pioneer Wholesale", 45, 16, 0.45, 7_100),
]

SUBSCRIPTIONS = [  # description, day of month, amount, start, price change (date, new amount), end
    ("CARD PURCHASE SALESFORCE.COM RECURRING", 3, 1_250.00, None, None, None),
    ("CARD PURCHASE HUBSPOT INC RECURRING", 5, 890.00, None, ("2026-05-01", 1_190.00), None),
    ("CARD PURCHASE SLACK TECHNOLOGIES RECURRING", 7, 487.50, None, None, None),
    ("CARD PURCHASE MICROSOFT 365 TEAMS RECURRING", 7, 286.00, "2025-11-01", None, None),
    ("CARD PURCHASE ZOOM.US RECURRING", 11, 299.90, None, None, None),
    ("CARD PURCHASE GOOGLE WORKSPACE RECURRING", 1, 336.00, None, ("2026-03-01", 403.20), None),
    ("CARD PURCHASE DROPBOX.COM RECURRING", 14, 150.00, None, None, None),
    ("CARD PURCHASE BOX.COM RECURRING", 18, 210.00, "2026-02-01", None, None),
    ("CARD PURCHASE NOTION LABS RECURRING", 20, 96.00, None, None, None),
    ("CARD PURCHASE CANVA.COM RECURRING", 22, 119.99, None, None, "2026-04-30"),
    ("CARD PURCHASE ADOBE INC RECURRING", 9, 89.99, None, None, None),
    ("CARD PURCHASE DOCUSIGN RECURRING", 16, 65.00, None, None, None),
]


def bday(d: pd.Timestamp) -> pd.Timestamp:
    """Roll weekends forward to Monday, like a bank posting date."""
    while d.weekday() >= 5:
        d += pd.Timedelta(days=1)
    return d


def season(d: pd.Timestamp) -> float:
    """Mild retail seasonality: holiday peak, post-holiday lull."""
    return 1 + 0.18 * np.cos(2 * np.pi * (d.dayofyear - 340) / 365)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tx: list[tuple] = []
    add = lambda d, desc, amt: tx.append((bday(d), desc, round(float(amt), 2)))

    # Invoices and the customer receipts they turn into.
    inv = []
    n = 1000
    for week_start in pd.date_range(START - pd.Timedelta(days=120), END, freq="W-MON"):
        trend = 1 + 0.12 * (week_start - START).days / 912
        for name, terms, late, p, mean in CUSTOMERS:
            if rng.random() > p:
                continue
            idate = week_start + pd.Timedelta(days=int(rng.integers(0, 5)))
            amt = round(rng.lognormal(np.log(mean * trend * season(idate)), 0.28), 2)
            due = idate + pd.Timedelta(days=terms)
            lag = late - 2 + rng.normal(0, max(3.0, late * 0.35))
            paid = bday(due + pd.Timedelta(days=int(round(max(-terms * 0.3, lag)))))
            n += 1
            inv.append((f"INV-{n}", name, idate.date(), due.date(), amt, paid.date() if paid <= END else None))
            if START <= paid <= END:
                add(paid, f"ACH DEPOSIT {name.upper()} REMIT", amt)
    inv = pd.DataFrame(inv, columns=["invoice_id", "customer", "invoice_date", "due_date", "amount", "paid_date"])
    inv = inv[(pd.to_datetime(inv.paid_date).fillna(END + pd.Timedelta(days=1)) >= START)]

    for d in pd.date_range(START, END):
        s, trend = season(d), 1 + 0.12 * (d - START).days / 912
        if d.weekday() < 5:  # card sales settle daily
            add(d, "STRIPE TRANSFER PAYOUT", rng.lognormal(np.log(2_350 * s * trend), 0.35))
        if d.weekday() == 4 and ((d - pd.Timestamp("2025-06-13")).days // 7) % 2 == 0:
            base = 37_400 * (1 + 0.06 * (d >= pd.Timestamp("2026-01-01")) - 0.05 * (d < pd.Timestamp("2025-01-01")))
            gross = base * (1.18 if d.month == 12 and d.day <= 14 and d.year == 2025 else 1) + rng.normal(0, 600)
            add(d, "GUSTO PAYROLL NET PAY", -gross)
            add(d, "GUSTO TAX IMPOUND", -gross * 0.36)
        if d.day == 1:
            add(d, "ACH RENT PEACHTREE INDUSTRIAL PROPERTIES", -(9_500 if d >= pd.Timestamp("2025-07-01") else 9_100))
            add(d, "AWS AMAZON WEB SERVICES", -rng.normal(2_300 * trend, 180))
        if d.day == 12:
            add(d, "SBA LOAN PMT 4471", -3_118.42)
        if d.day == 21:
            add(d, "AMEX EPAYMENT ACH PMT", -rng.normal(6_200 * s, 900))
        if d.day == 24:
            add(d, "GEORGIA POWER UTILITY", -rng.normal(1_150 + 450 * (d.month in (6, 7, 8, 1, 2)), 120))
        if d.day == 15 and d.month in (1, 4, 7, 10):
            add(d, "HISCOX BUSINESS INSURANCE", -2_865.00)
        if d.weekday() == 0:  # weekly ad spend
            add(d, "GOOGLE ADS 8831", -rng.normal(2_600 * s, 380))
            add(d, "FACEBK META ADS", -rng.normal(1_450 * s, 260))
        if d.weekday() == 2:  # weekly AP payment run to suppliers
            vendor = rng.choice(["ACH VENDOR PMT CONTINENTAL MFG", "ACH VENDOR PMT SOUTHERN PACKAGING",
                                 "ACH VENDOR PMT DELTA FREIGHT", "WIRE OUT SHENZHEN TRADING CO"], p=[.4, .2, .15, .25])
            add(d, vendor, -rng.lognormal(np.log(23_600 * s * trend * (1.25 if d.month in (9, 10) else 1)), 0.2))
        for desc, dom, amt, start, change, stop in SUBSCRIPTIONS:
            if d.day != dom or (start and d < pd.Timestamp(start)) or (stop and d > pd.Timestamp(stop)):
                continue
            price = change[1] if change and d >= pd.Timestamp(change[0]) else amt
            add(d, desc, -price)
        if rng.random() < 0.10:
            add(d, rng.choice(["POS PURCHASE OFFICE DEPOT", "POS PURCHASE HOME DEPOT", "CARD PURCHASE UBER TRIP",
                               "POS PURCHASE SHELL OIL"]), -rng.lognormal(np.log(140), 0.6))

    # Quarterly estimated taxes on the IRS calendar.
    for due, amt in [("2024-06-17", 17_200), ("2024-09-16", 17_900), ("2025-01-15", 18_600), ("2025-04-15", 31_400),
                     ("2025-06-16", 19_400), ("2025-09-15", 20_100), ("2026-01-15", 21_300),
                     ("2026-04-15", 34_800), ("2026-06-15", 22_600), ("2026-09-15", 23_400)]:
        add(pd.Timestamp(due), "IRS USATAXPYMT EFTPS", -amt)
    add(pd.Timestamp("2026-03-16"), "GA DEPT OF REVENUE TAX PMT", -6_850)

    df = pd.DataFrame(tx, columns=["date", "description", "amount"])
    df = df[(df.date >= START) & (df.date <= END)].sort_values(["date", "amount"], ascending=[True, False])
    df["balance"] = (212_000 + df.amount.cumsum()).round(2)
    df.to_csv(OUT / "bank_transactions.csv", index=False, date_format="%Y-%m-%d")
    inv.to_csv(OUT / "invoices.csv", index=False)
    print(f"{len(df):,} transactions, {len(inv):,} invoices, ending balance ${df.balance.iloc[-1]:,.0f}")


if __name__ == "__main__":
    main()
