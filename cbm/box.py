"""Turn parsed positions / loans into normalized credit boxes (one per lender per period)."""
import math
import re
from collections import defaultdict
import numpy as np


def _pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def dist(values, lo=None, hi=None):
    v = np.array([x for x in values if x is not None and not math.isnan(x)
                  and (lo is None or x >= lo) and (hi is None or x <= hi)], dtype=float)
    if len(v) == 0:
        return {"p10": None, "p50": None, "p90": None, "n": 0}
    return {"p10": _pct(v, 10), "p50": _pct(v, 50), "p90": _pct(v, 90), "n": int(len(v))}


def clean_label(x: str) -> str:
    x = re.sub(r"\s*&\s*", " and ", str(x))
    return re.sub(r"\s+", " ", x.replace(",", "")).strip()


def shares(weights: dict, min_share: float = 0.0):
    tot = sum(w for w in weights.values() if w and w > 0)
    if not tot:
        return {}
    out = {k: v / tot for k, v in weights.items() if v and v > 0 and v / tot >= min_share}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def hhi(sh: dict):
    return float(sum(v * v for v in sh.values())) if sh else None


def bdc_box(ticker, period, source, df, ind_axis=None, use_labels=None):
    """df: positions for one period."""
    fv = df.fv.clip(lower=0)
    debt = df[(~df.seniority.isin(["equity", "other"])) & (df.principal.fillna(0) > 0)]
    sen = shares(fv.groupby(df.seniority).sum().to_dict())
    # industry: from identifier text if it covers most of the book, else from tagged industry totals
    ind = {}
    df = df.copy()
    df["industry"] = df.industry.where(~df.industry.fillna("").str.match(r"(?i)total"))
    have = df[df.industry.notna()]
    if use_labels is None:
        use_labels = len(have) and have.fv.sum() > 0.5 * df.fv.sum()
    if use_labels and len(have):
        ind = shares({clean_label(k): v for k, v in have.groupby("industry").fv.sum().items()})
        ind_basis = "position labels"
    elif ind_axis:
        agg = {}
        for k, v in ind_axis.items():
            agg[clean_label(k)] = agg.get(clean_label(k), 0) + v
        ind = shares(agg)
        ind_basis = "tagged industry totals"
    else:
        ind_basis = "not tagged"
    issuer = df.ident.str.split(" \\| ").str[0].str.replace(r"\s+\d+(\.\d+)?$", "", regex=True)
    top10 = fv.groupby(issuer).sum().sort_values(ascending=False).head(10).sum() / fv.sum() if fv.sum() else None
    tenor = [(m - int(period[:4])) for m in debt.maturity_year.dropna() if 0 <= m - int(period[:4]) <= 15]
    return {
        "ticker": ticker, "family": "bdc", "period": period, "source": source,
        "n_positions": int(len(df)), "n_debt_positions": int(len(debt)),
        "total_fv_usd": float(fv.sum()),
        "size_usd": {**dist(debt.principal, 1e5), "basis": "position principal (lender hold)"},
        "seniority_mix": sen,
        "industry_mix": ind, "industry_basis": ind_basis,
        "geo_mix": {},
        "spread_bps": dist(debt.spread_bps, 50, 2500),
        "tenor_years": {"p50": float(np.median(tenor)) if tenor else None, "n": len(tenor)},
        "concentration": {"top10_issuer_share": float(top10) if top10 is not None else None,
                          "industry_hhi": hhi(ind)},
    }


def reit_box_from_loans(ticker, period, source, loans, geo_level="state"):
    amt = loans.amount
    prop = shares(amt.groupby(loans.property).sum().to_dict())
    geo = shares(amt.groupby(loans.geo.fillna("Unknown")).sum().to_dict())
    lt = shares(amt.groupby(loans.loan_type.fillna("Unspecified")).sum().to_dict())
    if lt.get("Unspecified", 0) > 0.5:
        lt = {}  # loan type not tagged per loan
    tenor = [m - int(period[:4]) for m in loans.maturity_year.dropna() if -1 <= m - int(period[:4]) <= 10]
    top10 = amt.sort_values(ascending=False).head(10).sum() / amt.sum()
    return {
        "ticker": ticker, "family": "mreit", "period": period, "source": source,
        "n_positions": int(len(loans)), "n_debt_positions": int(len(loans)),
        "total_fv_usd": float(amt.sum()),
        "size_usd": {**dist(amt), "basis": "loan face amount (Schedule IV / loan table)"},
        "seniority_mix": lt,  # for mREITs this is the loan type mix (senior / mezz as tagged)
        "property_mix": prop, "geo_mix": geo,
        "spread_bps": dist(loans.spread_bps, 50, 2500),
        "tenor_years": {"p50": float(np.median(tenor)) if tenor else None, "n": len(tenor)},
        "concentration": {"top10_issuer_share": float(top10), "industry_hhi": hhi(prop)},
    }


def reit_box_from_aggregates(ticker, period, source, agg, n_loans=None):
    prop = shares(agg["property"])
    geo = shares(agg.get("geo", {}))
    total = sum(agg["property"].values())
    mean = total / n_loans if n_loans else None
    return {
        "ticker": ticker, "family": "mreit", "period": period, "source": source,
        "n_positions": int(n_loans) if n_loans else None, "n_debt_positions": int(n_loans) if n_loans else None,
        "total_fv_usd": float(total),
        "size_usd": {"p10": None, "p50": None, "p90": None, "mean": mean, "n": int(n_loans) if n_loans else 0,
                     "basis": "mean = total loans / loan count (no loan-level table tagged)"},
        "seniority_mix": {}, "property_mix": prop, "geo_mix": geo,
        "spread_bps": {"p10": None, "p50": None, "p90": None, "n": 0},
        "tenor_years": {"p50": None, "n": 0},
        "concentration": {"top10_issuer_share": None, "industry_hhi": hhi(prop)},
    }
