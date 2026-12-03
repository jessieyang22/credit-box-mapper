"""Deal-to-lender fit scoring with plain-English reasons."""
import json
import re
import math
from pathlib import Path
from . import reit

BOXES = Path(__file__).resolve().parent.parent / "data" / "processed" / "credit_boxes.json"
CRE_TYPES = {"cre_bridge", "cre_acquisition", "cre_refi", "cre_construction"}
CORP_TYPES = {"corporate_growth", "venture_debt", "corporate_refi"}

SYNONYMS = {
    "software": ["software", "internet", "application", "saas", "technology", "it services"],
    "healthcare": ["health", "medical", "pharma", "drug", "biotech", "life science"],
    "biotech": ["drug", "biotech", "pharma", "life science", "health"],
    "fintech": ["financ", "software", "payments", "insurance"],
    "consumer": ["consumer", "retail", "restaurant", "food", "leisure"],
    "industrial": ["industrial", "capital goods", "machinery", "manufactur", "aerospace", "transport"],
    "services": ["business services", "professional", "commercial", "outsourc"],
}
VENTURE_DEFAULT = ["software", "internet", "technology", "drug", "biotech", "health", "application", "ecommerce"]
WEIGHTS = {
    "cre": {"size": 30, "property": 30, "geo": 15, "seniority": 10, "spread": 10, "tenor": 5},
    "corp": {"size": 30, "industry": 30, "seniority": 20, "spread": 15, "tenor": 5},
}


def money(x):
    return f"${x / 1e6:,.0f}M" if x >= 1e6 else f"${x / 1e3:,.0f}K"


def load_boxes(path=BOXES):
    return json.loads(Path(path).read_text())


def latest_by_lender(boxes):
    out = {}
    for b in boxes:
        if b["ticker"] not in out or b["period"] > out[b["ticker"]]["period"]:
            out[b["ticker"]] = b
    return out


def size_score(size, d):
    """Return (score 0-1, text) or (None, text)."""
    p10, p50, p90, mean = d.get("p10"), d.get("p50"), d.get("p90"), d.get("mean")
    if p10 and p50 and p90:
        inside = p10 <= size <= p90
        if inside:
            span = math.log(p90 / p50) if size >= p50 else math.log(p50 / p10)
            off = abs(math.log(size / p50)) / span if span > 0 else 0
            return 1 - 0.3 * off, f"median loan {money(p50)}, deal {money(size)} is inside p10-p90 ({money(p10)} to {money(p90)})"
        edge = p90 if size > p90 else p10
        dist = abs(math.log(size / edge))
        side = "above p90" if size > p90 else "below p10"
        return 0.6 * math.exp(-dist), f"median loan {money(p50)}, deal {money(size)} is {side} ({money(edge)})"
    if mean:
        z = abs(math.log(size / mean)) / math.log(3)
        return math.exp(-0.5 * z * z), f"mean loan {money(mean)} (no distribution tagged), deal {money(size)}"
    return None, "loan size not available in the filing data"


def match_terms(query):
    q = query.lower().strip()
    return SYNONYMS.get(q, [q])


def share_matching(mix, terms):
    return sum(v for k, v in mix.items() if any(t in k.lower() for t in terms))


def geo_share(geo_mix, state):
    st = state.upper()
    reg = reit.region_of(st)
    sshare = geo_mix.get(st, 0.0)
    rshare = sum(v for k, v in geo_mix.items() if reit.region_of(k) == reg and len(k) > 2) if reg else 0.0
    known = any((len(k) == 2) or reit.region_of(k) for k in geo_mix)
    return sshare, rshare, known, reg


def score_lender(deal: dict, b: dict):
    fam = "cre" if deal["type"] in CRE_TYPES else "corp"
    if (fam == "cre") != (b["family"] == "mreit"):
        return None
    w = dict(WEIGHTS[fam])
    comps, reasons = {}, []

    s, txt = size_score(deal["size"], b["size_usd"])
    comps["size"] = s
    reasons.append(txt)

    if fam == "cre":
        prop = deal.get("property")
        if prop:
            key = reit.norm_property(prop)
            sh = b.get("property_mix", {}).get(key, 0.0)
            comps["property"] = min(1.0, sh / 0.25) if b.get("property_mix") else None
            reasons.append(f"{sh:.0%} of its book is {key.replace('_', ' ')}")
        else:
            comps["property"] = None
        st = deal.get("state")
        if st and b.get("geo_mix"):
            ss, rs, known, reg = geo_share(b["geo_mix"], st)
            if known:
                comps["geo"] = min(1.0, max(ss / 0.10, rs / 0.30))
                reasons.append(f"{ss:.0%} in {st.upper()}" + (f", {rs:.0%} in the {reg} region" if rs else ""))
            else:
                comps["geo"] = None
                reasons.append("geography is not tagged by state or region")
        else:
            comps["geo"] = None
        mix = b.get("seniority_mix") or {}
        senior = sum(v for k, v in mix.items() if re.search(r"senior|first", k.lower())) if mix else None
        comps["seniority"] = min(1.0, senior / 0.7) if senior is not None and deal.get("seniority", "first_lien") == "first_lien" else None
        if senior is not None:
            reasons.append(f"{senior:.0%} of loans are tagged senior or first mortgage")
    else:
        terms = match_terms(deal["industry"]) if deal.get("industry") else (VENTURE_DEFAULT if deal["type"] == "venture_debt" else None)
        if terms and b.get("industry_mix"):
            sh = share_matching(b["industry_mix"], terms)
            comps["industry"] = min(1.0, sh / 0.25)
            label = deal.get("industry") or "venture-style tech and health"
            reasons.append(f"{sh:.0%} of its book is in {label} industries")
        else:
            comps["industry"] = None
            if terms:
                reasons.append("industry mix not tagged in the filing")
        mix = b.get("seniority_mix") or {}
        want = deal.get("seniority", "first_lien")
        sh = mix.get(want, 0.0)
        comps["seniority"] = min(1.0, sh / (0.6 if want == "first_lien" else 0.1)) if mix else None
        if mix:
            reasons.append(f"{sh:.0%} of its book is {want.replace('_', ' ')}")

    sp = b.get("spread_bps", {})
    tgt = deal.get("spread_bps")
    if tgt and sp.get("p10") and sp.get("p90"):
        if sp["p10"] <= tgt <= sp["p90"]:
            comps["spread"] = 1.0
        else:
            edge = sp["p10"] if tgt < sp["p10"] else sp["p90"]
            comps["spread"] = max(0.0, 1 - abs(tgt - edge) / 300)
        reasons.append(f"target spread {tgt:.0f} bps vs its p10-p90 {sp['p10']:.0f}-{sp['p90']:.0f} bps (median {sp['p50']:.0f})")
    else:
        comps["spread"] = None
    tn = b.get("tenor_years", {}).get("p50")
    comps["tenor"] = None
    if deal.get("tenor") and tn:
        comps["tenor"] = max(0.0, 1 - abs(deal["tenor"] - tn) / 4)
        reasons.append(f"median remaining tenor {tn:.1f}y vs deal {deal['tenor']}y")

    avail = {k: v for k, v in comps.items() if v is not None and k in w}
    used_w = sum(w[k] for k in avail)
    if not used_w:
        return None
    score = 100 * sum(w[k] * v for k, v in avail.items()) / used_w
    coverage = used_w / sum(w.values())
    # data thin: shrink toward 50 so missing evidence cannot produce a top score
    score = score * (0.5 + 0.5 * coverage)
    return {"ticker": b["ticker"], "score": round(score, 1), "coverage": round(coverage, 2), "period": b["period"],
            "components": {k: (round(v * 100) if v is not None else None) for k, v in comps.items()},
            "reason": "; ".join(reasons)}


def rank(deal: dict, boxes=None, top=None):
    boxes = boxes or load_boxes()
    res = [r for r in (score_lender(deal, b) for b in latest_by_lender(boxes).values()) if r]
    res.sort(key=lambda r: -r["score"])
    return res[:top] if top else res
