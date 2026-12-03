from pathlib import Path
from lxml import etree
from cbm import bdc, reit, ixbrl as ix

FIX = Path(__file__).parent / "fixtures" / "mini_bdc.xhtml"


def test_fact_value_scale_sign_and_dash():
    e = etree.Element("n", scale="6")
    e.text = "12.5"
    assert ix.fact_value(e) == 12_500_000
    e = etree.Element("n", scale="3", sign="-")
    e.text = "1,200"
    assert ix.fact_value(e) == -1_200_000
    e = etree.Element("n")
    e.text = "—"
    assert ix.fact_value(e) == 0.0


def test_bdc_parse_root_two_periods_and_fields():
    root = ix.load(FIX.read_bytes())
    rows, _ = bdc.parse_root(root, {"ticker": "TST", "form": "10-Q", "accession": "0-0"}, min_positions=1)
    assert {r["period"] for r in rows} == {"2026-09-30", "2025-12-31"}
    acme = [r for r in rows if r["period"] == "2026-09-30" and r["ident"].startswith("Acme")][0]
    assert acme["fv"] == 12_500_000 and acme["principal"] == 13_000_000
    assert round(acme["spread_bps"]) == 525
    assert acme["seniority"] == "first_lien"
    beta = [r for r in rows if r["ident"].startswith("Beta")][0]
    assert beta["seniority"] == "equity" and beta["fv"] == 1_200_000


def test_classify():
    assert bdc.classify("X | Second lien senior secured loan") == "second_lien"
    assert bdc.classify("X | One stop 1") == "first_lien"
    assert bdc.classify("X | Series B Preferred Stock", False) == "equity"
    assert bdc.classify("Co | Growth Capital Loan") == "first_lien"
    assert bdc.classify("Co | Affiliated Issuer") == "other"
    assert bdc.classify("Co | Senior subordinated notes") == "subordinated"


def test_maturity_parsing():
    assert bdc.parse_maturity("First-lien loan ($38,143 par, due 11/2029)") == 2029
    assert bdc.parse_maturity("Senior Secured, May 2028, 1-month SOFR + 7.89%") == 2028
    assert bdc.parse_maturity("no date here") is None


def test_reit_member_terms_and_normalizers():
    assert reit.parse_member_terms("SOFRPlus8Point95PercentDueDecember2026Member") == (895.0, 2026)
    assert reit.parse_member_terms("SOFRPlus2Point25PercentDueJanuary2026Member") == (225.0, 2026)
    assert reit.norm_property("Multifamily") == "multifamily"
    assert reit.norm_property("Office Building") == "office"
    assert reit.norm_property("Hospitality") == "hotel"
    assert reit.norm_geo("NY") == "NY"
    assert reit.norm_geo("gpmt:UnitedStatesMidwesternRegionMember") != ""
    assert reit.region_of("CA") == "West" and reit.region_of("NY") == "Northeast"
