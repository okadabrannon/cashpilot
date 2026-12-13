"""Transaction categorization: transparent keyword rules first, then a character n-gram model for the rest."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

# (pattern, category, group). Group drives how the forecaster treats the flow.
RULES: list[tuple[str, str, str]] = [
    (r"ACH DEPOSIT|REMIT|INVOICE PMT|CUSTOMER PMT", "Customer payments", "receivables"),
    (r"STRIPE|SQUARE|SHOPIFY PAY|PAYPAL TRANSFER|MERCHANT DEP", "Card & online sales", "variable"),
    (r"PAYROLL|ADP |PAYCHEX|GUSTO PAYROLL", "Payroll", "recurring"),
    (r"TAX IMPOUND|PAYROLL TAX|941", "Payroll taxes", "recurring"),
    (r"IRS|USATAXPYMT|EFTPS|DEPT OF REVENUE|FRANCHISE TAX", "Income & sales tax", "tax"),
    (r"\bRENT\b|LEASE|PROPERTIES", "Rent & facilities", "recurring"),
    (r"LOAN PMT|SBA|LINE OF CREDIT|INTEREST PMT", "Debt service", "recurring"),
    (r"INSURANCE|HISCOX|STATE FARM|HARTFORD", "Insurance", "recurring"),
    (r"POWER|ELECTRIC|WATER|UTILITY|COMCAST|AT&T", "Utilities", "recurring"),
    (r"AWS|AMAZON WEB SERVICES|AZURE|GOOGLE CLOUD|DIGITALOCEAN", "Cloud hosting", "recurring"),
    (r"SALESFORCE|HUBSPOT|SLACK|ZOOM|MICROSOFT 365|GOOGLE WORKSPACE|DROPBOX|BOX\.COM", "Software & SaaS", "recurring"),
    (r"GOOGLE ADS|META ADS|FACEBK|LINKEDIN ADS|BING ADS", "Advertising", "variable"),
    (r"VENDOR PMT|WIRE OUT|SUPPLIER|FREIGHT", "Suppliers & inventory", "variable"),
    (r"UBER|LYFT|SHELL|EXXON|CHEVRON|DEPOT|STAPLES|AIRLINES|HOTEL|MARRIOTT", "Supplies & travel", "variable"),
    (r"AMEX|CHASE CARD|CAPITAL ONE|CREDIT CARD", "Credit card payments", "recurring"),
]
GROUP = {cat: grp for _, cat, grp in RULES} | {"Other spend": "variable", "Other income": "variable"}


def _rule(desc: str) -> tuple[str | None, str | None]:
    for pat, cat, grp in RULES:
        if re.search(pat, desc, flags=re.I):
            return cat, grp
    return None, None


def categorize(tx: pd.DataFrame, min_confidence: float = 0.55) -> pd.DataFrame:
    """Adds category, group, source ('rule' | 'model' | 'default') and confidence columns."""
    out = tx.copy()
    hits = out.description.map(_rule)
    out["category"] = [h[0] for h in hits]
    out["source"] = np.where(out.category.notna(), "rule", None)
    out["confidence"] = np.where(out.category.notna(), 1.0, np.nan)

    known, unknown = out[out.category.notna()], out[out.category.isna()]
    if len(unknown) and known.category.nunique() > 1:
        clf = make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True, sublinear_tf=True),
            LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced"),
        )
        # Direction matters: inflows and outflows rarely share a category.
        text = lambda d: d.description + np.where(d.amount > 0, " __IN__", " __OUT__")
        clf.fit(text(known), known.category)
        proba = clf.predict_proba(text(unknown))
        best = proba.argmax(axis=1)
        out.loc[unknown.index, "category"] = clf.classes_[best]
        out.loc[unknown.index, "confidence"] = proba.max(axis=1).round(3)
        out.loc[unknown.index, "source"] = "model"
        low = out.index.isin(unknown.index) & (out.confidence < min_confidence)
        out.loc[low, "category"] = np.where(out.loc[low, "amount"] > 0, "Other income", "Other spend")
        out.loc[low, "source"] = "default"
    out["category"] = out.category.fillna(pd.Series(np.where(out.amount > 0, "Other income", "Other spend"), index=out.index))
    out["source"] = out.source.fillna("default")
    out["group"] = out.category.map(GROUP).fillna("variable")
    return out
