"""Inline XBRL helpers: contexts, scaled numeric facts."""
import re
from lxml import etree

X = "{http://www.xbrl.org/2003/instance}"
D = "{http://xbrl.org/2006/xbrldi}"
IX = "{http://www.xbrl.org/2013/inlineXBRL}"

IDENT_AXIS = "us-gaap:InvestmentIdentifierAxis"
IND_AXIS = "us-gaap:EquitySecuritiesByIndustryAxis"


def load(raw: bytes):
    return etree.fromstring(raw, parser=etree.XMLParser(huge_tree=True, recover=True))


def contexts(root) -> dict:
    """id -> (dims dict axis->member text, instant or None)"""
    out = {}
    for c in root.iter(X + "context"):
        dims = {}
        for e in c.iter(D + "explicitMember", D + "typedMember"):
            dims[e.get("dimension")] = "".join(e.itertext()).strip()
        inst = c.find(".//" + X + "instant")
        out[c.get("id")] = (dims, inst.text.strip() if inst is not None else None)
    return out


def fact_value(e):
    """Numeric value of an ix:nonFraction with scale and sign applied. None if not numeric."""
    txt = "".join(e.itertext()).strip()
    fmt = (e.get("format") or "").lower()
    if "zerodash" in fmt or "fixed-zero" in fmt or txt in ("—", "-", "–", ""):
        return 0.0
    t = txt.replace(",", "").replace("$", "").replace(" ", "")
    if "numcommadecimal" in fmt:
        t = txt.replace(".", "").replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    v *= 10 ** int(e.get("scale") or 0)
    if e.get("sign") == "-":
        v = -v
    return v


def humanize(member: str) -> str:
    m = member.split(":")[-1]
    m = re.sub(r"(Sector)?Member$", "", m)
    m = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m)
    return m.replace(" And ", " & ").strip()


def period_end(root):
    for e in root.iter(IX + "nonNumeric"):
        if e.get("name") == "dei:DocumentPeriodEndDate":
            return "".join(e.itertext()).strip()
