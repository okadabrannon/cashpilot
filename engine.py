"""Orchestration: load exports, categorize, simulate, backtest and summarize."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .categorize import categorize
from .forecast import H, Simulation, simulate
from .recurring import CADENCES, OVERLAP

COLUMN_ALIASES = {
    "date": ["date", "posted date", "posting date", "transaction date", "post date"],
    "description": ["description", "memo", "payee", "name", "details"],
    "amount": ["amount", "net amount", "value"],
    "balance": ["balance", "running balance", "ledger balance"],
}


@dataclass
class Result:
    tx: pd.DataFrame
    sim: Simulation
    backtest: pd.DataFrame
    summary: dict
    savings: pd.DataFrame
    floor: float


def _pick(cols: list[str], names: list[str]) -> str | None:
    low = {c.lower().strip(): c for c in cols}
    return next((low[n] for n in names if n in low), None)


def load_transactions(path, opening_balance: float | None = None) -> pd.DataFrame:
    raw = pd.read_csv(path)
    m = {k: _pick(list(raw.columns), v) for k, v in COLUMN_ALIASES.items()}
    if not (m["date"] and m["description"]):
        raise ValueError("bank export needs a date and a description column")
    df = pd.DataFrame({"date": pd.to_datetime(raw[m["date"]]), "description": raw[m["description"]].astype(str)})
    if m["amount"]:
        df["amount"] = pd.to_numeric(raw[m["amount"]].astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce")
    else:  # separate debit / credit columns
        deb, cred = _pick(list(raw.columns), ["debit", "withdrawal", "withdrawals"]), _pick(list(raw.columns), ["credit", "deposit", "deposits"])
        num = lambda c: pd.to_numeric(raw[c].astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce").fillna(0) if c else 0
        df["amount"] = num(cred) - num(deb).abs()
    df = df.dropna(subset=["amount"]).reset_index(drop=True)
    if m["balance"]:
        df["balance"] = pd.to_numeric(raw[m["balance"]].astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce")
        df = df.sort_values("date", kind="stable")
    else:
        if opening_balance is None:
            raise ValueError("no balance column: pass --opening-balance")
        df = df.sort_values("date", kind="stable")
        df["balance"] = opening_balance + df.amount.cumsum()
    return df.reset_index(drop=True)


def load_invoices(path) -> pd.DataFrame | None:
    if not path:
        return None
    inv = pd.read_csv(path)
    for c in ("invoice_date", "due_date", "paid_date"):
        inv[c] = pd.to_datetime(inv[c]) if c in inv else pd.NaT
    inv["amount"] = pd.to_numeric(inv["amount"], errors="coerce")
    return inv.dropna(subset=["invoice_date", "amount"])


def _balance_at(tx: pd.DataFrame, dates) -> np.ndarray:
    s = tx.sort_values("date").groupby("date").balance.last()
    return s.reindex(s.index.union(dates)).ffill().loc[dates].to_numpy()


def backtest(tx: pd.DataFrame, inv: pd.DataFrame | None, origins_weeks=(13, 17, 21, 26, 30, 35, 39),
             sims: int = 1000) -> tuple[pd.DataFrame, float]:
    """Re-run the forecast as if it were made 13-39 weeks ago and score it against what really happened.

    Returns per-origin scores and a band-calibration factor c. Bands are widened by c so that ~80% of
    past actuals fell inside; each origin's reported coverage uses a c fitted on the *other* origins
    (leave-one-out), so the coverage figure is never scored on data it was tuned on."""
    end, rows, us = tx.date.max(), [], []
    for w in origins_weeks:
        as_of = end - pd.Timedelta(weeks=w)
        if (as_of - tx.date.min()).days < 26 * 7:
            continue
        sim = simulate(tx, inv, as_of, sims=sims, seed=w)
        n = min(H, w)
        actual = _balance_at(tx, sim.weeks[:n])
        p10, p50, p90 = (q[:n] for q in sim.quantiles())
        past = tx[(tx.date > as_of - pd.Timedelta(weeks=13)) & (tx.date <= as_of)]
        naive = sim.opening + past.amount.sum() / 13 * np.arange(1, n + 1)
        scale = np.mean(np.abs(actual))
        half = np.maximum((p90 - p10) / 2, 1.0)
        us.append(np.abs(actual - p50) / half)
        rows.append({"as_of": as_of.date(), "weeks": n,
                     "error_pct": float(np.mean(np.abs(p50 - actual)) / scale),
                     "naive_error_pct": float(np.mean(np.abs(naive - actual)) / scale),
                     "raw_coverage_80": float(np.mean(us[-1] <= 1)),
                     "end_actual": float(actual[-1]), "end_forecast": float(p50[-1])})
    bt = pd.DataFrame(rows)
    if not len(bt):
        return bt, 1.0
    fit = lambda u: float(np.clip(np.quantile(np.concatenate(u), 0.8), 1.0, 3.0))
    bt["coverage_80"] = [float(np.mean(us[i] <= fit(us[:i] + us[i + 1:]))) if len(us) > 1 else float(np.mean(us[i] <= 1))
                         for i in range(len(us))]
    return bt, fit(us)


def savings_leads(streams: pd.DataFrame) -> pd.DataFrame:
    """Consolidation and price-creep leads, with a conservative annual dollar value."""
    if streams.empty:
        return pd.DataFrame(columns=["lead", "detail", "annual_value"])
    live = streams[streams.active & (streams.amount < 0)]
    rows = []
    for fam, members in OVERLAP.items():
        hit = live[live.key.map(lambda k: any(m in k for m in members))]
        if len(hit) >= 2:
            keep = hit.annual_cost.idxmin()  # most expensive stays (costs are negative)
            drop = hit.drop(index=keep)
            rows.append({"lead": f"Consolidate {fam}",
                         "detail": f"{len(hit)} tools: " + ", ".join(k.title() for k in hit.key),
                         "annual_value": float(-drop.annual_cost.sum() / 2)})  # shared tools count half
    per_year = {c: v[2] for c, v in CADENCES.items()}
    for s in live.itertuples():
        for f in s.flags:
            if f.startswith("price up"):
                pct = float(f.split()[2].rstrip("%")) / 100
                rows.append({"lead": f"Renegotiate {s.key.title()}", "detail": f"price up {pct:.0%} since first seen",
                             "annual_value": float(-s.amount * per_year[s.cadence] * pct / (1 + pct))})
    return pd.DataFrame(rows).sort_values("annual_value", ascending=False).reset_index(drop=True)


def run(transactions, invoices=None, floor: float = 50_000, opening_balance=None, sims: int = 4000,
        as_of=None) -> Result:
    tx = categorize(load_transactions(transactions, opening_balance))
    inv = load_invoices(invoices)
    as_of = pd.Timestamp(as_of) if as_of else tx.date.max()
    sim = simulate(tx, inv, as_of, sims=sims)
    bt, c = backtest(tx, inv)
    med = np.median(sim.balance, axis=0)
    sim.balance = med + c * (sim.balance - med)  # calibrated spread around the median path
    sim.meta["band_scale"] = c
    p10, p50, p90 = sim.quantiles()
    below = (sim.balance < floor).mean(0)
    path_breach = float((sim.balance.min(1) < floor).mean())
    low = int(np.argmin(p50))
    risky = np.nonzero(below >= 0.2)[0]
    sav = savings_leads(sim.streams)
    cust = sim.customers
    streams = sim.streams
    monthly_recurring = float(-streams.loc[streams.active & (streams.amount < 0), "annual_cost"].sum() / 12) if len(streams) else 0.0
    summary = {
        "as_of": as_of.date().isoformat(), "cash_today": sim.opening, "floor": floor,
        "low_p50": float(p50[low]), "low_week": sim.weeks[low].date().isoformat(), "low_p10": float(p10.min()),
        "end_p50": float(p50[-1]), "end_p10": float(p10[-1]), "end_p90": float(p90[-1]),
        "breach_prob": path_breach, "first_risk_week": sim.weeks[risky[0]].date().isoformat() if len(risky) else None,
        "monthly_recurring": monthly_recurring,
        "savings_annual": float(sav.annual_value.sum()) if len(sav) else 0.0,
        "open_ar": float(cust.open_ar.sum()) if len(cust) else 0.0,
        "overdue_ar": float(cust.overdue_ar.sum()) if len(cust) else 0.0,
        "cash_tied_up": float(cust.cash_tied_up.sum()) if len(cust) else 0.0,
        "transactions": int(len(tx)), "auto_categorized": float((tx.source != "default").mean()),
        "model_categorized": int((tx.source == "model").sum()), "sims": sim.meta["sims"],
        "bt_accuracy": float(1 - bt.error_pct.mean()) if len(bt) else None,
        "bt_naive_accuracy": float(1 - bt.naive_error_pct.mean()) if len(bt) else None,
        "bt_error_reduction": float(1 - bt.error_pct.mean() / bt.naive_error_pct.mean()) if len(bt) else None,
        "bt_coverage": float(bt.coverage_80.mean()) if len(bt) else None,
        "bt_raw_coverage": float(bt.raw_coverage_80.mean()) if len(bt) else None,
        "band_scale": c, "bt_origins": int(len(bt)),
    }
    summary["below_floor_by_week"] = below.round(4).tolist()
    return Result(tx, sim, bt, summary, sav, floor)
