"""Command line: cashpilot BANK.csv [--invoices AR.csv] [--floor 50000] [--out reports]"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .engine import run
from .report import render_html, write_excel

C = {"c": "\033[96m", "g": "\033[92m", "y": "\033[93m", "r": "\033[91m", "m": "\033[95m", "d": "\033[2m", "x": "\033[0m"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cashpilot", description="13-week cash flow forecast from a bank export.")
    ap.add_argument("transactions", help="bank transaction export (CSV): date, description, amount [, balance]")
    ap.add_argument("--invoices", help="open + paid invoices (CSV): customer, invoice_date, due_date, amount, paid_date")
    ap.add_argument("--floor", type=float, default=50_000, help="minimum cash you want to keep (default 50,000)")
    ap.add_argument("--opening-balance", type=float, help="needed only if the export has no balance column")
    ap.add_argument("--company", default="Northwind Supply Co.")
    ap.add_argument("--sims", type=int, default=4000)
    ap.add_argument("--out", default="reports")
    a = ap.parse_args(argv)

    t = time.time()
    res = run(a.transactions, a.invoices, floor=a.floor, opening_balance=a.opening_balance, sims=a.sims)
    out = Path(a.out)
    html = render_html(res, out / "cash_forecast.html", company=a.company)
    xlsx = write_excel(res, out / "cash_forecast.xlsx")
    s = res.summary
    risk = s["breach_prob"]
    rc = C["r"] if risk >= .5 else C["y"] if risk >= .2 else C["g"]
    print(f"\n{C['m']}cashpilot{C['x']} {C['d']}· 13-week cash forecast · {s['sims']:,} simulated futures{C['x']}\n")
    print(f"  Cash today          {C['c']}${s['cash_today']:>12,.0f}{C['x']}")
    print(f"  Low point (median)  ${s['low_p50']:>12,.0f}  {C['d']}week of {s['low_week']}{C['x']}")
    print(f"  Chance below floor  {rc}{risk:>12.0%}{C['x']}  {C['d']}floor ${s['floor']:,.0f}{C['x']}")
    print(f"  Cash in 13 weeks    {C['g']}${s['end_p50']:>12,.0f}{C['x']}  {C['d']}80% range ${s['end_p10']:,.0f} – ${s['end_p90']:,.0f}{C['x']}")
    if s["bt_accuracy"] is not None:
        print(f"  Backtest accuracy   {s['bt_accuracy']:>12.1%}  {C['d']}vs {s['bt_naive_accuracy']:.1%} run-rate · "
              f"{s['bt_coverage']:.0%} inside 80% range{C['x']}")
    print(f"  Money found         {C['g']}${s['savings_annual']:>12,.0f}{C['x']}  {C['d']}per year in subscription leads{C['x']}")
    print(f"\n  {C['d']}report{C['x']} {html}\n  {C['d']}excel {C['x']} {xlsx}\n  {C['d']}done in {time.time() - t:.1f}s{C['x']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
