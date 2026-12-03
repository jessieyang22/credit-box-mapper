"""Download (cached), parse and write normalized credit boxes. `python -m cbm build`"""
import json
from pathlib import Path
import pandas as pd
from . import sec, bdc, reit, box

OUT = Path(__file__).resolve().parent.parent / "data" / "processed"
BDCS = ["ARCC", "HTGC", "TPVG", "OBDC", "GBDC", "FSK", "TSLX", "MAIN", "GSBD", "CGBD"]


def build_bdc(t):
    f = sec.filings(t)[0]
    rows, ind = bdc.parse_filing(f)
    df = pd.DataFrame(rows)
    boxes = []
    latest = df[df.period == df.period.max()]
    lab = latest[latest.industry.notna()]
    use_labels = bool(len(lab) and lab.fv.sum() > 0.5 * latest.fv.sum())
    for period, g in df.groupby("period"):
        boxes.append(box.bdc_box(t, period, f"{f['form']} filed {f['date']} ({f['accession']})", g, ind.get(period), use_labels))
    return boxes, df


def _loan_boxes(t, f, loans_df, min_n=8):
    out = []
    for period, g in loans_df.groupby("period"):
        if len(g) >= min_n:
            out.append(box.reit_box_from_loans(t, period, f"{f['form']} filed {f['date']} ({f['accession']})", g))
    return out


def build_reit(t):
    boxes = []
    q = sec.filings(t, forms=("10-Q",))[0]
    ks = sec.filings(t, forms=("10-K",))
    if t in ("BXMT", "TRTX", "LADR"):
        agg = reit.aggregates(q)
        counts = reit.loan_counts(q)
        for inst in sorted(agg)[-2:]:
            boxes.append(box.reit_box_from_aggregates(t, inst, f"{q['form']} filed {q['date']} ({q['accession']})", agg[inst], counts.get(inst)))
    elif t == "ACRE":
        for f in (q, ks[0]):
            df = pd.DataFrame(reit.loan_rows(f))
            if len(df):
                df = df[df.period == f["report_date"]]
                boxes += _loan_boxes(t, f, df)
    elif t == "GPMT":
        for f in ks[:2]:
            df = pd.DataFrame(reit.loan_rows(f))
            if len(df):
                df = df[df.period == f["report_date"]]
                boxes += _loan_boxes(t, f, df)
    return boxes


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    allboxes, notes = [], {}
    for t in BDCS:
        try:
            b, df = build_bdc(t)
            allboxes += b
            print(t, [(x["period"], x["n_positions"]) for x in b], flush=True)
        except Exception as e:  # keep going; report honestly
            notes[t] = repr(e)
            print(t, "FAILED", e, flush=True)
    for t in ["BXMT", "TRTX", "LADR", "ACRE", "GPMT"]:
        try:
            b = build_reit(t)
            allboxes += b
            print(t, [(x["period"], x["n_positions"]) for x in b], flush=True)
        except Exception as e:
            notes[t] = repr(e)
            print(t, "FAILED", e, flush=True)
    (OUT / "credit_boxes.json").write_text(json.dumps(allboxes, indent=1))
    flat = []
    for b in allboxes:
        flat.append({"ticker": b["ticker"], "family": b["family"], "period": b["period"], "n": b["n_positions"],
                     "total_usd_bn": round(b["total_fv_usd"] / 1e9, 2),
                     "size_p10": b["size_usd"]["p10"], "size_p50": b["size_usd"]["p50"], "size_p90": b["size_usd"]["p90"],
                     "size_mean": b["size_usd"].get("mean"),
                     "spread_p50_bps": b["spread_bps"]["p50"], "tenor_p50_yrs": b["tenor_years"]["p50"],
                     "top_mix": json.dumps({k: round(v, 3) for k, v in list((b.get("industry_mix") or b.get("property_mix") or {}).items())[:4]}),
                     "seniority_mix": json.dumps({k: round(v, 3) for k, v in b["seniority_mix"].items()})})
    pd.DataFrame(flat).to_csv(OUT / "credit_boxes.csv", index=False)
    if notes:
        (OUT / "build_notes.json").write_text(json.dumps(notes, indent=1))
    return allboxes


if __name__ == "__main__":
    main()
