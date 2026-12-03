"""Mandate drift: compare the last two periods per lender and flag shifts."""
from .score import load_boxes, money

MIX_PP = 0.03  # flag share moves of 3 percentage points or more
SIZE_REL = 0.15
SPREAD_BPS = 25


SKIP = {"other", "unspecified_debt", "Unspecified"}


def _mix_changes(a, b, label, kind):
    out = []
    for k in set(a) | set(b):
        if k in SKIP:
            continue
        x, y = a.get(k, 0.0), b.get(k, 0.0)
        if x < 0.005 and y >= 0.02:
            out.append((abs(y), f"new {kind} entered: {k} (0% to {y:.1%})"))
        elif y < 0.005 and x >= 0.02:
            out.append((abs(x), f"exited {kind}: {k} ({x:.1%} to 0%)"))
        elif abs(y - x) >= MIX_PP:
            d = "rose" if y > x else "fell"
            out.append((abs(y - x), f"share of {k} {label} {d} from {x:.1%} to {y:.1%}"))
    return out


def lender_drift(old, new):
    f = []
    f += _mix_changes(old.get("property_mix", {}), new.get("property_mix", {}), "loans", "property type")
    f += _mix_changes(old.get("industry_mix", {}), new.get("industry_mix", {}), "industry", "industry")
    f += _mix_changes(old.get("seniority_mix", {}), new.get("seniority_mix", {}), "seniority", "seniority class") if new["family"] == "bdc" else []
    geo_o, geo_n = old.get("geo_mix", {}), new.get("geo_mix", {})
    f += _mix_changes(geo_o, geo_n, "geography", "geography")
    so, sn = old["size_usd"].get("p50"), new["size_usd"].get("p50")
    if so and sn and abs(sn / so - 1) >= SIZE_REL:
        f.append((abs(sn / so - 1) / 2, f"median loan size {'up' if sn > so else 'down'} {abs(sn / so - 1):.0%}, {money(so)} to {money(sn)}"))
    mo, mn = old["size_usd"].get("mean"), new["size_usd"].get("mean")
    if mo and mn and abs(mn / mo - 1) >= SIZE_REL:
        f.append((abs(mn / mo - 1) / 2, f"mean loan size {'up' if mn > mo else 'down'} {abs(mn / mo - 1):.0%}, {money(mo)} to {money(mn)}"))
    po, pn = old["spread_bps"].get("p50"), new["spread_bps"].get("p50")
    if po and pn and abs(pn - po) >= SPREAD_BPS:
        f.append((abs(pn - po) / 1000, f"median spread {'wider' if pn > po else 'tighter'} by {abs(pn - po):.0f} bps ({po:.0f} to {pn:.0f})"))
    to, tn = old["total_fv_usd"], new["total_fv_usd"]
    if to and abs(tn / to - 1) >= 0.10:
        f.append((abs(tn / to - 1) / 3, f"book {'grew' if tn > to else 'shrank'} {abs(tn / to - 1):.0%}, ${to / 1e9:.1f}B to ${tn / 1e9:.1f}B"))
    return [t for _, t in sorted(f, key=lambda x: -x[0])]


def pairs(boxes):
    by = {}
    for b in boxes:
        by.setdefault(b["ticker"], []).append(b)
    for t, bs in by.items():
        bs.sort(key=lambda b: b["period"])
        if len(bs) >= 2:
            yield t, bs[-2], bs[-1]


def report(boxes=None) -> str:
    boxes = boxes or load_boxes()
    lines = ["# Mandate drift report", "",
             "Compares the last two periods in each lender's filings. Flags: mix moves of 3 points or more, median size moves of 15% or more, "
             "median spread moves of 25 bps or more, and industries or property types entering or leaving.", ""]
    for t, old, new in sorted(pairs(boxes)):
        fl = lender_drift(old, new)
        lines.append(f"## {t} ({new['family']}), {old['period']} to {new['period']}")
        lines.append("")
        lines += [f"- {x}" for x in fl[:8]] if fl else ["- No shift above the flag thresholds."]
        lines.append("")
    return "\n".join(lines)
