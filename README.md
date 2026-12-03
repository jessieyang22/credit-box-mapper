# credit-box-mapper

Infers lender credit boxes from public SEC filings, scores how well a deal fits each lender, and flags when a lender's mandate drifts between filings.

It was built as a small proxy for the problem that [Forward](https://useforward.co) works on. It is an independent side project, not affiliated with Forward, and it uses public data only.

## What Forward does

Forward (YC Fall 2026, San Francisco) is a private credit deal-routing network. Debt advisors bring borrower deals: CRE bridge, acquisition, refinance and construction loans, corporate growth debt and venture debt. Forward matches each deal to lender mandates, which it calls "credit boxes", and returns fit scores.

Sources: [useforward.co](https://useforward.co) and [ycombinator.com/companies/useforward](https://www.ycombinator.com/companies/useforward).

## The problem

The site describes the market as "fragmented and opaque". Lender mandates change and advisors cannot see them. Lender attention is the bottleneck. An advisor who sends a deal to the wrong lender wastes a week. A lender who sees too many misfit deals stops reading.

So a credit box has two hard parts. You have to know it, and you have to know when it moves.

## What I built

A Python CLI with four steps.

1. **Fetch and parse.** SEC EDGAR only, with a polite User-Agent, under 10 requests per second, and a local cache in `data/raw/` (gitignored).
2. **Credit box per lender and period.** Loan size p10/p50/p90, seniority mix, industry or property type mix, geography where tagged, spread p10/p50/p90, tenor, and concentration (top 10 issuer share, HHI). Written to `data/processed/credit_boxes.json` and `.csv`.
3. **Matcher.** Takes a deal profile and returns a 0 to 100 fit score per lender with a plain-English reason.
4. **Drift report.** Compares the last two periods per lender and writes a markdown report.

Lenders and periods that parsed:

| Family | Lender | Periods | Source and method |
|---|---|---|---|
| BDC | ARCC, HTGC, TPVG, OBDC, FSK, TSLX, MAIN, GSBD, CGBD | 2025-12-31 and 2026-09-30 | Latest 10-Q inline XBRL, investment-level facts. The 10-Q carries the prior year-end comparative. |
| BDC | GBDC | 2025-09-30 and 2026-09-30 | FY2026 10-K inline XBRL |
| mREIT | BXMT, TRTX, LADR | 2025-12-31 and 2026-09-30 | 10-Q XBRL tables of loans by property type and geography (aggregates, no loan-level data) |
| mREIT | ACRE | 2025-12-31 and 2026-09-30 | Loan-level XBRL rows from the 10-K and the 10-Q |
| mREIT | GPMT | 2024-12-31 and 2025-12-31 | Schedule IV loan-level XBRL from the last two 10-Ks |

That is 15 lenders. Tried and dropped: KREF (loan tables are not tagged per loan, only 1 usable row), ARI (not in the SEC ticker file I pulled), BXSL and PSEC (parsed, but seniority or period alignment was not clean enough for me to trust).

## How to run

```bash
python3 -m venv .venv && .venv/bin/pip install requests pandas lxml pytest
.venv/bin/python -m cbm build      # downloads about 300 MB of filings into data/raw/ the first time
.venv/bin/python -m cbm match --type cre_bridge --size 25e6 --property multifamily --state CA
.venv/bin/python -m cbm match --type venture_debt --size 15e6 --industry software --spread 700
.venv/bin/python -m cbm drift --out drift_report.md
.venv/bin/python -m pytest -q
```

Deal types: `cre_bridge`, `cre_acquisition`, `cre_refi`, `cre_construction`, `corporate_growth`, `venture_debt`, `corporate_refi`. CRE deals are scored against the mREITs. Corporate and venture deals are scored against the BDCs.

Scoring weights. CRE: size 30, property type 30, state 15, senior share 10, spread 10, tenor 5. Corporate: size 30, industry 30, seniority 20, spread 15, tenor 5. A component with no data is dropped and the rest are re-weighted. The final score is then scaled by `0.5 + 0.5 * coverage`, so a lender with thin data cannot rank first on a few fields.

## Results

A real run on the filings above. Full output is in `samples/` (`example_matches.txt`, `drift_report.md`, `credit_boxes.json`).

### Example matches

| Deal | Top matches | Why the top one won |
|---|---|---|
| CRE bridge, $25M, multifamily, CA | ACRE 89, GPMT 75, TRTX 72, LADR 65, BXMT 53 | ACRE: median loan $47M, deal inside its p10-p90 ($9M to $90M), 25% multifamily, 10% in CA, 99% senior |
| CRE refi, $80M, office, NY | ACRE 83, GPMT 68, LADR 56, BXMT 54, TRTX 44 | ACRE: 31% of its book is in NY and 24% is office. GPMT is 43% office but $80M is above its p90 of $75M |
| Venture debt, $15M, software, 700 bps | HTGC 95, TPVG 90, ARCC 87, OBDC 84, TSLX 82 | HTGC: median loan $21M, 31% software, 96% first lien. TPVG is 40% software but its median loan is only $4M |
| Corporate growth, $40M, healthcare, 550 bps | HTGC 92, OBDC 89, TSLX 72, ARCC 70, MAIN 64 | HTGC: 47% of its book is healthcare. MAIN loses points because $40M is above its p90 of $34M and its industries are not tagged |

Each match prints a reason line. Example: `median loan $47M, deal $25M is inside p10-p90 ($9M to $90M); 25% of its book is multifamily; 10% in CA`.

### Drift findings (last two periods)

- **ACRE**, Dec 2025 to Sep 2026: NY share of loans fell from 38.2% to 30.5%. Industrial rose from 20.9% to 25.0%. Retail entered (0% to 3.6%). Office fell from 28.6% to 24.0%.
- **LADR**, same window: office fell from 26.7% to 21.7% while multifamily rose from 55.7% to 60.3%. The loan book grew 33%.
- **HTGC**, same window: Defense Technologies rose from 3.0% to 6.5% of the book and System Software fell from 6.7% to 2.5%. Median spread widened 30 bps.
- **CGBD**, same window: Healthcare fell from 19.4% to 11.7%, subordinated debt fell from 12.4% to 6.6%, and first lien rose from 76.3% to 81.7%.
- **GPMT**, Dec 2024 to Dec 2025: mixed-use fell from 14.1% to 7.8% of loans and retail rose from 3.7% to 8.5%. Office stayed the largest bucket at about 43%.

## Limits

Read these before trusting any score.

- **Public lenders only.** BDCs and mREITs are not the private credit funds, banks and debt funds on Forward's network. This is a proxy and a cold-start prior, not a mandate.
- **Filings lag.** The data is as of the last quarter end and was filed weeks later. A mandate that changed last month is not here.
- **Holdings are not the mandate.** A box inferred from what a lender holds shows what it bought, not what it will buy next, and it misses its own written limits.
- **BDC size is the lender's hold, not the deal size.** I use position principal. A BDC in a club deal holds only a slice, so deal size is usually larger than the hold.
- **mREIT size is thin.** Only ACRE and GPMT have loan-level data, so p10/p50/p90 exist only for them. TRTX has a mean (total over loan count). BXMT and LADR have no size at all, so their fit scores rest on property type and geography.
- **Tenor is mostly missing.** Maturity is tagged for HTGC and TSLX and some others. For most BDCs it is not tagged and the tenor field is empty.
- **Industry mix is missing for MAIN and GSBD.** Their filings do not tag industry in a form I could parse.
- **Seniority is read from text** such as "First lien" or "One stop" in the investment name. FSK does not label seniority per position, so it shows as unspecified debt. Venture and growth capital loans are treated as senior secured.
- **Venture lender spreads are noisy.** HTGC and TPVG quote spreads over prime with floors, so the spread range is wide and not comparable to SOFR spreads.
- **Geography** is tagged by state for ACRE, by region for GPMT, TRTX and BXMT, and not at all for LADR. A state query on a region-only lender uses the region share.
- **Drift windows differ.** Most are 9 months (Dec to Sep). GBDC is 12 months and GPMT is 12 months. Size drift on very small positions (for example GBDC) can be noise.
- BXSL, PSEC, KREF and ARI are not covered. See above.
- This is not investment advice and the scores are not calibrated against real placement outcomes.

## How it could plug into Forward

- **Cold-start prior.** When a new lender joins, seed its credit box with the nearest public peer (a CRE bridge lender gets ACRE-like priors) until it has real mandate data.
- **Drift as a signal.** Track which lenders drift toward or away from a property type or industry, and rank them higher for deals in the growing bucket.
- **Reasons for advisors.** The plain-English reason line is a template for explaining a match to an advisor, so they know why a lender was suggested.
- **Calibration.** Fit scores here are hand-weighted. Forward has real outcomes (who replied, who quoted, who closed). Those can fit the weights.
- **Public side of the market.** Public BDCs and mREITs are lenders Forward's advisors can already reach. Their boxes can fill the long tail where Forward has no mandate data yet.

## Layout

```
cbm/sec.py      EDGAR client: User-Agent, 5 req/s, cache
cbm/ixbrl.py    inline XBRL contexts and scaled facts
cbm/bdc.py      BDC schedule of investments parser
cbm/reit.py     mREIT loan table parsers
cbm/box.py      normalized credit box
cbm/score.py    fit scoring and reasons
cbm/drift.py    drift report
tests/          pytest with small fixtures
samples/        one real run's outputs
```
