"""Parse commercial mortgage REIT loan portfolios from inline XBRL (10-Q/10-K).

Two layers:
  aggregates(): portfolio mix by property type and by geography (tagged tables, one number per member).
  loan_rows(): loan-level rows from Schedule IV style facts when the issuer tags them per loan.
"""
import re
from collections import defaultdict
from . import ixbrl as ix
from . import sec

PROP_AXIS = "srt:MortgageLoansOnRealEstateDescriptionTypeOfPropertyAxis"
GEO_AXIS = "srt:StatementGeographicalAxis"
LOANTYPE_AXES = ("srt:MortgageLoansOnRealEstateLoanTypeAxis", "srt:MortgageLoansOnRealEstateDescriptionLoanCategoryAxis")
EXTRA_OK = {"srt:ConsolidatedEntitiesAxis"}

AMOUNT_CONCEPTS = [
    "us-gaap:FinancingReceivableExcludingAccruedInterestBeforeAllowanceForCreditLoss",
    "us-gaap:FinancingReceivableBeforeAllowanceForCreditLossAndFee",
    "trtx:LoanCommitmentPrincipalAmount",
    "srt:MortgageLoansOnRealEstateFaceAmountOfMortgages",
    "us-gaap:MortgageLoansOnRealEstateCommercialAndConsumerNet",
    "us-gaap:MortgageLoansOnRealEstate",
]

PROP_NORMAL = [
    ("multifamily", r"multi.?family|apartment|residential rental"),
    ("office", r"office"),
    ("hotel", r"hotel|hospitality|lodging"),
    ("industrial", r"industrial|warehouse|logistics|self.?storage|storage"),
    ("retail", r"retail|shopping"),
    ("mixed_use", r"mixed"),
    ("condo", r"condo|residential"),
    ("life_science", r"life.?science|lab"),
    ("land", r"land|development"),
]
STATE_REGION = {}
for region, states in {
    "Northeast": "CT ME MA NH RI VT NJ NY PA", "Midwest": "IL IN MI OH WI IA KS MN MO NE ND SD",
    "South": "DE DC FL GA MD NC SC VA WV AL KY MS TN AR LA OK TX", "West": "AZ CO ID MT NV NM UT WY AK CA HI OR WA",
}.items():
    for s in states.split():
        STATE_REGION[s] = region
STATE_NAMES = {"alabama": "AL", "arizona": "AZ", "california": "CA", "colorado": "CO", "connecticut": "CT", "florida": "FL",
               "georgia": "GA", "illinois": "IL", "massachusetts": "MA", "maryland": "MD", "michigan": "MI", "nevada": "NV",
               "new jersey": "NJ", "new york": "NY", "north carolina": "NC", "ohio": "OH", "oregon": "OR", "pennsylvania": "PA",
               "tennessee": "TN", "texas": "TX", "utah": "UT", "virginia": "VA", "washington": "WA", "district of columbia": "DC"}


def norm_property(label: str) -> str:
    t = label.lower()
    for name, pat in PROP_NORMAL:
        if re.search(pat, t):
            return name
    return "other"


def norm_geo(label: str) -> str:
    """Return a 2-letter state, a region name, or a cleaned label."""
    raw = label.split(":")[-1]
    raw = re.sub(r"Member$", "", raw)
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw).replace("United States", "").strip()
    if re.fullmatch(r"[A-Z]{2}", raw):
        return raw
    low = words.lower()
    for n, s in STATE_NAMES.items():
        if low == n or low.startswith(n):
            return s
    m = re.search(r"\b(AL|AZ|CA|CO|CT|DC|FL|GA|IL|MA|MD|MI|NC|NJ|NV|NY|OH|OR|PA|TN|TX|UT|VA|WA)\b$", words)
    if m:
        return m.group(1)
    return words or raw


def region_of(geo: str):
    if geo in STATE_REGION:
        return STATE_REGION[geo]
    for r in ("Northeast", "Midwest", "South", "West"):
        if r.lower() in geo.lower():
            return r
    return None


def humanize(m):
    return ix.humanize(m)


def aggregates(f):
    root = ix.load(sec.get(sec.doc_url(f), binary=True))
    ctx = ix.contexts(root)
    got = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))  # axis -> inst -> concept -> member -> value
    for e in root.iter(ix.IX + "nonFraction"):
        name = e.get("name")
        if name not in AMOUNT_CONCEPTS:
            continue
        dims, inst = ctx.get(e.get("contextRef"), ({}, None))
        if inst is None:
            continue
        core = {a: m for a, m in dims.items() if a not in EXTRA_OK}
        if len(core) != 1:
            continue
        ((axis, member),) = core.items()
        if axis not in (PROP_AXIS, GEO_AXIS):
            continue
        v = ix.fact_value(e)
        if v is not None and v > 0:
            got[axis][inst][name][member] = v
    out = defaultdict(dict)
    for axis, key in ((PROP_AXIS, "property"), (GEO_AXIS, "geo")):
        for inst, concepts in got[axis].items():
            for c in AMOUNT_CONCEPTS:  # first concept with at least 3 members wins
                mem = concepts.get(c)
                if mem and len(mem) >= 3:
                    agg = defaultdict(float)
                    for m, v in mem.items():
                        agg[norm_property(humanize(m)) if key == "property" else norm_geo(m)] += v
                    out[inst][key] = dict(agg)
                    out[inst]["amount_concept"] = c
                    break
    return {k: v for k, v in out.items() if "property" in v}


LOAN_CONCEPTS = {
    "srt:MortgageLoansOnRealEstateFaceAmountOfMortgages": "face",
    "us-gaap:MortgageLoansOnRealEstate": "carrying",
    "us-gaap:MortgageLoansOnRealEstateCommercialAndConsumerNet": "carrying",
    "srt:MortgageLoansOnRealEstateInterestRate": "rate",
    "us-gaap:LoansReceivableBasisSpreadOnVariableRate": "spread",
}
MONTHS = "January February March April May June July August September October November December".split()


def parse_member_terms(member: str):
    """ACRE style loan members, e.g. SOFRPlus8Point95PercentDueDecember2026Member."""
    m = re.search(r"Plus(\d+)(?:Point(\d+))?Percent", member)
    spread = round(float(f"{m.group(1)}.{m.group(2) or 0}") * 100, 2) if m else None
    y = re.search(r"Due(?:" + "|".join(MONTHS) + r")?(20\d\d)", member)
    return spread, int(y.group(1)) if y else None


def loan_rows(f, min_loans: int = 8):
    """Loan-level rows: contexts with a property axis and >=1 further identifying member and a face/carrying amount."""
    root = ix.load(sec.get(sec.doc_url(f), binary=True))
    ctx = ix.contexts(root)
    rows = defaultdict(dict)
    for e in root.iter(ix.IX + "nonFraction"):
        name = e.get("name")
        if name not in LOAN_CONCEPTS:
            continue
        dims, inst = ctx.get(e.get("contextRef"), ({}, None))
        if PROP_AXIS not in dims or len(dims) < 3:
            continue
        key = tuple(sorted(dims.items()))
        v = ix.fact_value(e)
        r = rows[key]
        r.setdefault(LOAN_CONCEPTS[name], v)
        if inst:
            r["period"] = inst
    out = []
    for key, r in rows.items():
        dims = dict(key)
        amount = r.get("face") or r.get("carrying")
        if not amount or "period" not in r:
            continue
        others = [m for a, m in dims.items() if a not in (PROP_AXIS, GEO_AXIS) and a not in LOANTYPE_AXES]
        loantype = next((dims[a] for a in LOANTYPE_AXES if a in dims), None)
        spread, mat = (None, None)
        for m in list(dims.values()):
            s, y = parse_member_terms(m)
            spread, mat = spread or s, mat or y
        if r.get("spread") is not None:
            spread = r["spread"] * 1e4
        out.append(dict(ticker=f["ticker"], period=r["period"], property=norm_property(humanize(dims[PROP_AXIS])),
                        geo=norm_geo(dims.get(GEO_AXIS, "")) if GEO_AXIS in dims else None,
                        loan_type=humanize(loantype) if loantype else None, amount=amount,
                        rate_pct=(r["rate"] * 100 if r.get("rate") else None), spread_bps=spread, maturity_year=mat,
                        loan_ident=";".join(others)))
    return out


def loan_counts(f):
    """Total number of loans by instant, from undimensioned count facts (used for a mean-size proxy)."""
    root = ix.load(sec.get(sec.doc_url(f), binary=True))
    ctx = ix.contexts(root)
    out = {}
    for e in root.iter(ix.IX + "nonFraction"):
        n = e.get("name", "")
        if re.search(r":(NumberOfLoans|NumberOfMortgageLoansReceivable|NumberOfLoansHeldForInvestment)$", n):
            dims, inst = ctx.get(e.get("contextRef"), ({}, None))
            if inst and not dims:
                out[inst] = ix.fact_value(e)
    return out
