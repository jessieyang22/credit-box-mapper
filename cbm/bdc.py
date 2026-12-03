"""Parse BDC schedules of investments from inline XBRL (investment-level facts)."""
import re
from collections import defaultdict
from lxml import etree
from . import ixbrl as ix
from . import sec

NUM = {
    "us-gaap:InvestmentOwnedAtFairValue": "fv",
    "us-gaap:InvestmentOwnedAtCost": "cost",
    "us-gaap:InvestmentOwnedBalancePrincipalAmount": "principal",
    "us-gaap:InvestmentOwnedUnderlyingFaceAmountAtMarketValue": "principal",
    "us-gaap:InvestmentBasisSpreadVariableRate": "spread",
    "us-gaap:InvestmentInterestRate": "rate",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def classify(text: str, has_principal: bool = True) -> str:
    t = text.lower()
    if t.rstrip().endswith("affiliated issuer"):
        return "other"
    if t.startswith("debt investments"):
        return "first_lien"
    if re.search(r"warrant|equity|preferred|common|membership|partnership|units|shares|\bllc interest|royalt", t) \
            and not re.search(r"lien|loan|note|debt", t):
        return "equity"
    if "second lien" in t or "second-lien" in t or "2nd lien" in t:
        return "second_lien"
    if re.search(r"first lien|first-lien|one stop|unitranche|last out|senior secured|secured debt|senior loan|term loan|revolv|delayed draw|senior debt|first out", t):
        return "first_lien"
    if re.search(r"growth capital|venture", t):
        return "first_lien"  # venture and growth capital loans are senior secured
    if re.search(r"subordinated|mezz|junior|senior unsecured|unsecured", t):
        return "subordinated"
    if re.search(r"preferred|common|equity|warrant|membership|interest", t):
        return "equity"
    return "unspecified_debt" if has_principal else "other"


def parse_maturity(text: str, explicit=None):
    s = explicit or text
    m = re.search(r"(?:due|maturity)\s*(\d{1,2})/(\d{1,2})?/?(\d{4})", s, re.I) or re.search(r"\b(\d{1,2})/(\d{4})\b", s)
    if m:
        g = [x for x in m.groups() if x]
        return int(g[-1])
    m = re.search(r"(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(20\d\d)", s)
    if m:
        return int(m.group(2))
    return None


def industry_from_ident(ticker: str, text: str):
    if ticker == "HTGC":
        parts = [p.strip() for p in text.split(",")]
        if len(parts) > 3 and parts[0] in ("Debt Investments", "Equity", "Warrant", "Warrants"):
            return parts[1]
    if ticker == "FSK":
        m = re.match(r".* \| (.+?)(?: \d+)?$", text)
        if m and m.group(1).strip() != text.split(" | ")[0].strip():
            return m.group(1)
    return None


def parse_filing(f: dict, max_periods: int = 2):
    """Return list of position dicts and per-period industry dict for the filing's instants."""
    return parse_root(ix.load(sec.get(sec.doc_url(f), binary=True)), f, max_periods, min_positions=25)


def parse_root(root, f: dict, max_periods: int = 2, min_positions: int = 25):
    ctx = ix.contexts(root)
    pos = defaultdict(dict)  # (ident, instant) -> fields
    ind = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))  # inst -> industry -> sig -> fv
    ident_ctx_has_range = set()
    for e in root.iter(ix.IX + "nonFraction", ix.IX + "nonNumeric"):
        c = e.get("contextRef")
        dims, inst = ctx.get(c, ({}, None))
        name = e.get("name")
        if inst is None:
            continue
        if ix.IDENT_AXIS in dims:
            if any(a.startswith("srt:RangeAxis") or "FairValueBy" in a for a in dims):
                continue
            key = (dims[ix.IDENT_AXIS], inst)
            d = pos[key]
            if name in NUM:
                v = ix.fact_value(e)
                if v is not None and NUM[name] not in d:
                    d[NUM[name]] = v
            elif name.endswith(("MaturityMonthAndYear", "InvestmentDueDate", "MaturityDate")):
                d.setdefault("maturity_text", "".join(e.itertext()))
        elif ix.IND_AXIS in dims and name == "us-gaap:InvestmentOwnedAtFairValue":
            if any("Hierarchy" in a or "Range" in a or "Valuation" in a or "Measurement" in a for a in dims):
                continue
            v = ix.fact_value(e)
            sig = tuple(sorted(a for a in dims if a != ix.IND_AXIS))
            if v is not None:
                ind[inst][ix.humanize(dims[ix.IND_AXIS])][sig] += v
    # keep the two latest instants having a real schedule
    by_inst = defaultdict(int)
    for (_, inst), d in pos.items():
        if "fv" in d:
            by_inst[inst] += 1
    insts = sorted([i for i, n in by_inst.items() if n >= min_positions], reverse=True)[:max_periods]
    rows = []
    for (ident, inst), d in pos.items():
        if inst not in insts or "fv" not in d:
            continue
        if re.search(r",\s*Total\b|\bTotal\s", ident) and f["ticker"] == "HTGC":
            continue
        sen = classify(ident, "principal" in d and d["principal"] > 0)
        rows.append(dict(
            ticker=f["ticker"], period=inst, source=f"{f['form']} {f['accession']}", ident=ident,
            seniority=sen, fv=d.get("fv"), cost=d.get("cost"), principal=d.get("principal"),
            spread_bps=(d["spread"] * 1e4 if d.get("spread") is not None else None),
            rate_pct=(d["rate"] * 100 if d.get("rate") is not None else None),
            maturity_year=parse_maturity(ident, d.get("maturity_text")),
            industry=industry_from_ident(f["ticker"], ident)))
    if f["ticker"] == "HTGC":  # older layout: "Debt Investments <Industry> and <Company>, ..."
        known = sorted({r["industry"] for r in rows if r["industry"]}, key=len, reverse=True)
        for r in rows:
            if r["industry"] is None:
                rest = re.sub(r"^(Debt Investments|Equity, Investments|Warrants?, Investments|Equity Investments|Warrant Investments)[, ]*", "", r["ident"])
                for k in known:
                    if rest.startswith(k):
                        r["industry"] = k
                        break
    industries = {}
    for inst in insts:
        tot = {}
        for name, sigs in ind.get(inst, {}).items():
            tot[name] = max(sigs.values())  # one consistent slice per industry
        industries[inst] = tot
    return rows, industries
