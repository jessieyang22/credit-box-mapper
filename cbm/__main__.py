import argparse
import sys
from . import score, drift


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cbm", description="Infer lender credit boxes from SEC filings, score deal fit, detect drift.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="download (cached) SEC filings and write data/processed/credit_boxes.json")
    m = sub.add_parser("match", help="rank lenders for a deal")
    m.add_argument("--type", required=True, choices=sorted(score.CRE_TYPES | score.CORP_TYPES))
    m.add_argument("--size", type=float, required=True, help="deal size in USD, e.g. 25e6")
    m.add_argument("--property", help="CRE property type, e.g. multifamily")
    m.add_argument("--industry", help="corporate industry, e.g. software")
    m.add_argument("--state", help="two letter state, CRE only")
    m.add_argument("--seniority", default="first_lien", choices=["first_lien", "second_lien", "subordinated"])
    m.add_argument("--spread", type=float, help="target spread in bps")
    m.add_argument("--tenor", type=float, help="target tenor in years")
    m.add_argument("--top", type=int, default=5)
    m.add_argument("--json", action="store_true")
    d = sub.add_parser("drift", help="write the markdown drift report")
    d.add_argument("--out", help="output path (default: print)")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        from . import build
        build.main()
    elif a.cmd == "match":
        deal = dict(type=a.type, size=a.size, property=a.property, industry=a.industry, state=a.state,
                    seniority=a.seniority, spread_bps=a.spread, tenor=a.tenor)
        res = score.rank(deal, top=a.top)
        if a.json:
            import json
            print(json.dumps(res, indent=1))
            return
        for i, r in enumerate(res, 1):
            print(f"{i}. {r['ticker']}  fit {r['score']:.0f}/100  (data coverage {r['coverage']:.0%}, as of {r['period']})")
            print(f"   {r['reason']}")
    elif a.cmd == "drift":
        txt = drift.report()
        if a.out:
            open(a.out, "w").write(txt)
        else:
            print(txt)


if __name__ == "__main__":
    main()
