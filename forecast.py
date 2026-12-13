"""13-week cash forecast by Monte Carlo simulation.

Every flow is modeled the way it actually behaves:

* receivables  - each open invoice is paid on a date drawn from that customer's own payment history,
                 conditioned on how old the invoice already is; future invoices follow the same rule
* recurring    - detected payroll, rent, SaaS, loans etc. are placed on their calendar dates
* tax          - estimated taxes land on the IRS due dates (Jan 15, Apr 15, Jun 15, Sep 15)
* variable     - card sales, suppliers, ads and everything else: 26-week run-rate x last year's seasonal
                 index x multiplicative noise resampled in 4-week blocks, with the same blocks shared
                 across categories so related flows (sales and supplier spend) move together
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import recurring as rec

H = 13  # weeks


@dataclass
class Simulation:
    as_of: pd.Timestamp
    opening: float
    weeks: pd.DatetimeIndex               # week-ending dates
    balance: np.ndarray                   # sims x H end-of-week balance
    components: dict[str, np.ndarray]     # name -> sims x H flows
    ar_by_customer: dict[str, np.ndarray] # customer -> H expected receipts (open + new)
    ar_open_by_customer: dict[str, np.ndarray]
    streams: pd.DataFrame
    customers: pd.DataFrame
    meta: dict = field(default_factory=dict)

    def quantiles(self, qs=(0.1, 0.5, 0.9)) -> np.ndarray:
        return np.quantile(self.balance, qs, axis=0)


def _week_index(offset_days):
    return (np.asarray(offset_days) - 1) // 7


def customer_behavior(inv: pd.DataFrame, as_of: pd.Timestamp, lookback_days: int = 365) -> pd.DataFrame:
    """Days-to-pay and days-late per customer, from invoices settled before as_of."""
    paid = inv[inv.paid_date.notna() & (inv.paid_date <= as_of) & (inv.paid_date > as_of - pd.Timedelta(days=lookback_days))]
    paid = paid.assign(dtp=(paid.paid_date - paid.invoice_date).dt.days, late=(paid.paid_date - paid.due_date).dt.days,
                       terms=(paid.due_date - paid.invoice_date).dt.days)
    open_ = inv[(inv.invoice_date <= as_of) & (inv.paid_date.isna() | (inv.paid_date > as_of))]
    open_ = open_.assign(overdue=(as_of - open_.due_date).dt.days.clip(lower=0))
    rows = []
    for cust in sorted(set(paid.customer) | set(open_.customer)):
        p, o = paid[paid.customer == cust], open_[open_.customer == cust]
        w = p.amount if len(p) else None
        rows.append({
            "customer": cust,
            "terms": int(p.terms.median()) if len(p) else int((o.due_date - o.invoice_date).dt.days.median()),
            "avg_days_to_pay": float(np.average(p.dtp, weights=w)) if len(p) else np.nan,
            "avg_days_late": float(np.average(p.late, weights=w)) if len(p) else np.nan,
            "on_time_rate": float((p.late <= 0).mean()) if len(p) else np.nan,
            "paid_12m": float(p.amount.sum()),
            "open_ar": float(o.amount.sum()),
            "overdue_ar": float(o.loc[o.overdue > 0, "amount"].sum()),
            "invoices": int(len(p)),
        })
    df = pd.DataFrame(rows)
    df["cash_tied_up"] = (df.paid_12m / 365 * df.avg_days_late.clip(lower=0)).round(2)  # avg balance carried by lateness
    return df.sort_values("cash_tied_up", ascending=False).reset_index(drop=True)


def _weekly_history(tx: pd.DataFrame, as_of: pd.Timestamp, weeks: int) -> pd.DataFrame:
    """Weekly sums by category for the `weeks` weeks ending at as_of (row 0 = oldest)."""
    off = (as_of - tx.date).dt.days  # 0 = as_of day
    wk = weeks - 1 - off // 7
    m = (wk >= 0) & (wk < weeks)
    t = tx[m].assign(w=wk[m])
    return t.pivot_table(index="w", columns="category", values="amount", aggfunc="sum").reindex(range(weeks)).fillna(0.0)


def _draw_blocks(rng, sims: int, n_recent: int) -> np.ndarray:
    """sims x H indices into the last n_recent weeks, drawn as 4-week blocks (keeps short-run autocorrelation).
    The same indices are shared by every category so that, e.g., sales and supplier spend move together."""
    starts = rng.integers(0, max(1, n_recent - 3), size=(sims, (H + 3) // 4))
    return (starts[:, :, None] + np.arange(4)).reshape(sims, -1)[:, :H]


def seasonal_index(weekly: np.ndarray, have_analog: bool, base_weeks: int = 26) -> np.ndarray:
    """Seasonal ratio for each upcoming week, read off the same calendar one year earlier.

    `weekly` holds NW = 52 + base_weeks weeks ending at as_of. Rows 0..base_weeks-1 are the year-ago
    twin of the recent base window; rows base_weeks..base_weeks+H-1 are the year-ago twin of the
    forecast horizon. ratio_k = year-ago week k (3-week centered mean) / year-ago base-window mean."""
    if not have_analog:
        return np.ones(H)
    base = weekly[:base_weeks].mean()
    if abs(base) < 1e-9:
        return np.ones(H)
    ahead = np.convolve(weekly[base_weeks - 1: base_weeks + H + 1], np.ones(3) / 3, mode="valid")
    return np.clip(ahead / base, 0.4, 2.5)


def _seasonal_draws(weekly: np.ndarray, ridx: np.ndarray, have_analog: bool, recent_weeks: int) -> np.ndarray:
    """26-week run-rate x seasonal index x multiplicative noise from recent 4-week blocks.
    Falls back to additive noise for flows that change sign or sit near zero."""
    recent = weekly[-recent_weeks:]
    level = recent.mean()
    idx = seasonal_index(weekly, have_analog, recent_weeks)
    mixed = (recent > 0).any() and (recent < 0).any()
    if abs(level) < 1e-9 or mixed:
        return recent[ridx] - level + level * idx
    return level * idx * (recent[ridx] / level)


def simulate(tx: pd.DataFrame, inv: pd.DataFrame | None, as_of: pd.Timestamp, sims: int = 2000,
             seed: int = 7, recent_weeks: int = 26) -> Simulation:
    rng = np.random.default_rng(seed)
    tx = tx[tx.date <= as_of].copy()
    opening = float(tx.sort_values("date").balance.iloc[-1])
    weeks = pd.date_range(as_of + pd.Timedelta(days=7), periods=H, freq="7D")
    end = weeks[-1]

    # ---- recurring streams on their calendar -------------------------------------------------
    streams = rec.detect(tx, as_of)
    use_inv = inv is not None and len(inv)
    tx["key"] = tx.description.map(rec.merchant_key)
    recurring_keys = tx.loc[tx.group.eq("recurring"), "key"]
    scheduled_keys = set(streams.loc[streams.active & streams.key.isin(recurring_keys), "key"]) if len(streams) else set()
    future = rec.schedule(streams[streams.key.isin(scheduled_keys)], as_of, end) if scheduled_keys else pd.DataFrame(columns=["date", "key", "category", "amount", "fixed"])
    components: dict[str, np.ndarray] = {}
    for cat, g in future.groupby("category"):
        arr = np.zeros((sims, H))
        for r in g.itertuples():
            k = int(_week_index((r.date - as_of).days))
            if r.fixed:
                arr[:, k] += r.amount
            else:  # variable-amount bills (cards, utilities, cloud) wobble around their run-rate
                arr[:, k] += r.amount * np.clip(rng.normal(1, 0.12, sims), 0.6, 1.4)
        components[cat] = arr

    # ---- estimated taxes on the IRS calendar --------------------------------------------------
    taxes = tx[tx.description.str.contains(r"IRS|EFTPS|USATAXPYMT", case=False) & (tx.amount < 0)]
    if len(taxes):
        amt = float(taxes.sort_values("date").amount.tail(3).median())
        arr = np.zeros((sims, H))
        for y in (as_of.year, as_of.year + 1):
            for m, d in ((1, 15), (4, 15), (6, 15), (9, 15)):
                due = pd.Timestamp(y, m, d)
                while due.weekday() >= 5:
                    due += pd.Timedelta(days=1)
                if as_of < due <= end:
                    arr[:, int(_week_index((due - as_of).days))] += amt
        if arr.any():
            components["Income & sales tax"] = arr

    # ---- variable flows: run-rate x seasonal index x bootstrapped noise ------------------------
    var_mask = tx.group.eq("variable") | (tx.group.eq("recurring") & ~tx.key.isin(scheduled_keys))
    if not use_inv:
        var_mask |= tx.group.eq("receivables")
    NW = 52 + recent_weeks
    hist = _weekly_history(tx[var_mask], as_of, NW)
    have_analog = (as_of - tx.date.min()).days // 7 >= NW
    ridx = _draw_blocks(rng, sims, recent_weeks)
    for j, cat in enumerate(hist.columns):
        components[cat] = components.get(cat, 0) + _seasonal_draws(hist[cat].to_numpy(), ridx, have_analog, recent_weeks)

    # ---- receivables: invoice-level payment timing --------------------------------------------
    ar_cust, ar_open = {}, {}
    customers = pd.DataFrame()
    if use_inv:
        inv = inv[inv.invoice_date <= as_of]
        customers = customer_behavior(inv, as_of)
        paid = inv[inv.paid_date.notna() & (inv.paid_date <= as_of)]
        dtp_all = (paid.paid_date - paid.invoice_date).dt.days.to_numpy()
        open_ = inv[inv.paid_date.isna() | (inv.paid_date > as_of)]
        nw = NW
        inv_hist = inv.assign(w=(nw - 1 - (as_of - inv.invoice_date).dt.days // 7))
        inv_hist = inv_hist[(inv_hist.w >= 0) & (inv_hist.w < nw)]
        agg = inv_hist.groupby("w").amount.sum().reindex(range(nw), fill_value=0).to_numpy()
        inv_idx = seasonal_index(agg, have_analog, recent_weeks)
        total = np.zeros((sims, H))
        for cust in customers.customer:
            p = paid[paid.customer == cust]
            dtp = (p.paid_date - p.invoice_date).dt.days.to_numpy()
            if len(dtp) < 4:
                terms = customers.loc[customers.customer == cust, "terms"].iloc[0]
                dtp = np.concatenate([dtp, terms + (dtp_all - np.median(dtp_all))])
            arr, arr_open = np.zeros((sims, H)), np.zeros((sims, H))
            for o in open_[open_.customer == cust].itertuples():  # open invoices, conditioned on age
                age = (as_of - o.invoice_date).days
                cand = dtp[dtp > age]
                lag = rng.choice(cand, sims) if len(cand) >= 3 else age + rng.exponential(10, sims) + 1
                k = _week_index(np.maximum(1, lag - age)).astype(int)
                ok = k < H
                np.add.at(arr_open, (np.nonzero(ok)[0], k[ok]), o.amount)
            weekly = inv_hist[inv_hist.customer == cust].groupby("w").amount.sum().reindex(range(nw), fill_value=0).to_numpy()
            rec_w = weekly[-recent_weeks:]
            for w in range(H):  # invoices not yet issued, then paid on this customer's clock
                amt = rec_w[ridx[:, w]] * inv_idx[w]
                k = _week_index(7 * w + 3 + rng.choice(dtp, sims)).astype(int)
                ok = (k < H) & (amt > 0)
                np.add.at(arr, (np.nonzero(ok)[0], k[ok]), amt[ok])
            arr += arr_open
            total += arr
            ar_cust[cust], ar_open[cust] = arr.mean(0), arr_open.mean(0)
        components["Customer payments"] = total

    flows = sum(components.values())
    balance = opening + np.cumsum(flows, axis=1)
    return Simulation(as_of, opening, weeks, balance, components, ar_cust, ar_open, streams, customers,
                      {"sims": sims, "have_analog": have_analog, "scheduled_streams": len(scheduled_keys)})
