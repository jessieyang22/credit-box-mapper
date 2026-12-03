"""Minimal SEC EDGAR client: polite UA, <10 req/s, on-disk cache under data/raw/."""
import json, time, hashlib
from pathlib import Path
import requests

UA = "credit-box-mapper research contact@example.com"
RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
_last = [0.0]
MIN_GAP = 0.2  # 5 req/s, well under the 10/s limit


def get(url: str, binary: bool = False):
    RAW.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(url.encode()).hexdigest()[:12] + "_" + url.rsplit("/", 1)[-1][:60]
    path = RAW / key
    if path.exists():
        return path.read_bytes() if binary else path.read_text(errors="replace")
    wait = MIN_GAP - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}, timeout=120)
    _last[0] = time.time()
    r.raise_for_status()
    path.write_bytes(r.content)
    return r.content if binary else r.text


def cik_for(ticker: str) -> str:
    data = json.loads(get("https://www.sec.gov/files/company_tickers.json"))
    for row in data.values():
        if row["ticker"].upper() == ticker.upper():
            return f"{row['cik_str']:010d}"
    raise KeyError(ticker)


def filings(ticker: str, forms=("10-K", "10-Q")):
    """Return recent filings (newest first) as dicts: form, accession, date, report_date, primary doc, cik."""
    cik = cik_for(ticker)
    sub = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
    rec = sub["filings"]["recent"]
    out = []
    for i, f in enumerate(rec["form"]):
        if f in forms:
            out.append(dict(ticker=ticker, cik=cik, form=f, accession=rec["accessionNumber"][i],
                            date=rec["filingDate"][i], report_date=rec["reportDate"][i],
                            doc=rec["primaryDocument"][i]))
    return out


def doc_url(f) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(f['cik'])}/{f['accession'].replace('-', '')}/{f['doc']}"
