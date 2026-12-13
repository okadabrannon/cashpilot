"""Recurring payment detection: cadence, amount stability, next due dates, price creep and tool overlap."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

CADENCES = {  # name: (expected days between charges, tolerance, charges per year)
    "weekly": (7, 1.5, 52), "biweekly": (14, 2.5, 26), "monthly": (30.4, 4, 12),
    "quarterly": (91.3, 8, 4), "annual": (365, 15, 1),
}

# Bills whose price only moves in steps, so a jump is a real price increase rather than usage.
STEP_PRICED = {"Software & SaaS", "Insurance", "Rent & facilities", "Debt service"}

# Tools that do the same job. Two active members of one family is a consolidation lead.
OVERLAP = {
    "team chat": ["SLACK", "TEAMS", "GOOGLE CHAT"],
    "video calls": ["ZOOM", "TEAMS", "WEBEX", "GOTOMEETING"],
    "file storage": ["DROPBOX", "BOX.COM", "GOOGLE WORKSPACE", "MICROSOFT 365"],
    "CRM": ["SALESFORCE", "HUBSPOT", "PIPEDRIVE", "ZOHO"],
    "e-signature": ["DOCUSIGN", "ADOBE SIGN", "HELLOSIGN", "DROPBOX SIGN"],
    "design": ["CANVA", "ADOBE", "FIGMA"],
}


def merchant_key(desc: str) -> str:
    """Normalize a bank description to a stable merchant key."""
    s = re.sub(r"\d+", " ", desc.upper())
    s = re.sub(r"\b(CARD PURCHASE|POS PURCHASE|RECURRING|ACH|PMT|EPAYMENT|INC|LLC|CO|THE)\b", " ", s)
    s = re.sub(r"[^A-Z&. ]", " ", s)
    return re.sub(r"\s+", " ", s).strip() or desc.upper()


@dataclass
class Stream:
    key: str
    category: str
    cadence: str
    amount: float
    first: pd.Timestamp
    last: pd.Timestamp
    next_due: pd.Timestamp
    n: int
    fixed: bool
    active: bool
    flags: list[str]


def detect(tx: pd.DataFrame, as_of: pd.Timestamp, min_count: int = 3) -> pd.DataFrame:
    """Return one row per recurring stream found in the categorized transactions."""
    rows: list[Stream] = []
    df = tx.assign(key=tx.description.map(merchant_key), sign=np.sign(tx.amount))
    for (key, sign), g in df.groupby(["key", "sign"]):
        if len(g) < min_count or g.group.iloc[0] in ("receivables", "tax"):
            continue
        days = g.date.sort_values().drop_duplicates()
        gaps = days.diff().dt.days.dropna().to_numpy()
        if len(gaps) < min_count - 1:
            continue
        med = float(np.median(gaps))
        cadence = next((c for c, (d, tol, _) in CADENCES.items() if abs(med - d) <= tol), None)
        if cadence is None:
            continue
        d, tol, _ = CADENCES[cadence]
        if np.mean(np.abs(gaps - d) <= tol * 1.6) < 0.7:
            continue  # too irregular to schedule
        amts = g.sort_values("date").amount.abs().to_numpy()
        recent = amts[-3:]
        cv = float(np.std(recent) / np.mean(recent)) if np.mean(recent) else 0
        last = g.date.max()
        step = pd.Timedelta(days=round(d))
        nxt = last + step
        if cadence == "monthly":  # keep the calendar day for monthly bills
            nxt = last + pd.DateOffset(months=1)
        active = last + pd.Timedelta(days=d * 1.6 + 3) >= as_of
        flags = []
        early = np.median(amts[: min(3, len(amts))])
        step_priced = g.category.iloc[0] in STEP_PRICED
        if step_priced and len(amts) >= 4 and recent[-1] > early * 1.08 and cv < 0.05:
            flags.append(f"price up {recent[-1] / early - 1:.0%}")
        if not active:
            flags.append("stopped")
        rows.append(Stream(key, g.category.iloc[0], cadence, float(np.mean(recent)) * sign, g.date.min(), last,
                           nxt, len(g), cv < 0.08, active, flags))

    out = pd.DataFrame([r.__dict__ for r in rows])
    if out.empty:
        return out
    per_year = out.cadence.map({c: v[2] for c, v in CADENCES.items()})
    out["annual_cost"] = (out.amount * per_year).round(2)
    live = out[out.active & (out.amount < 0)]
    for fam, members in OVERLAP.items():
        hit = [k for k in live.key if any(m in k for m in members)]
        if len(hit) >= 2:
            for k in hit:
                others = ", ".join(h.title() for h in hit if h != k)
                out.loc[out.key == k, "flags"] = out.loc[out.key == k, "flags"].map(lambda f: f + [f"overlaps {others} ({fam})"])
    return out.sort_values("annual_cost").reset_index(drop=True)


def schedule(streams: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Expand active streams into dated future payments between start (exclusive) and end (inclusive)."""
    out = []
    for s in streams[streams.active].itertuples():
        d = s.next_due
        while d <= start:
            d = d + (pd.DateOffset(months=1) if s.cadence == "monthly" else pd.Timedelta(days=round(CADENCES[s.cadence][0])))
        while d <= end:
            pay = d
            while pay.weekday() >= 5:
                pay += pd.Timedelta(days=1)
            if pay <= end:
                out.append((pay, s.key, s.category, s.amount, s.fixed))
            d = d + (pd.DateOffset(months=1) if s.cadence == "monthly" else pd.Timedelta(days=round(CADENCES[s.cadence][0])))
    return pd.DataFrame(out, columns=["date", "key", "category", "amount", "fixed"])
