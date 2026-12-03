from cbm import score, drift


def mreit(t, p10, p50, p90, prop, geo, period="2026-09-30"):
    return {"ticker": t, "family": "mreit", "period": period, "total_fv_usd": 2e9,
            "size_usd": {"p10": p10, "p50": p50, "p90": p90, "n": 40},
            "seniority_mix": {"Senior": 0.95}, "property_mix": prop, "geo_mix": geo,
            "spread_bps": {"p10": None, "p50": None, "p90": None, "n": 0}, "tenor_years": {"p50": None, "n": 0}}


def bdc_box(t, p50, ind, first_lien, period="2026-09-30"):
    return {"ticker": t, "family": "bdc", "period": period, "total_fv_usd": 1e9,
            "size_usd": {"p10": p50 / 10, "p50": p50, "p90": p50 * 5, "n": 100},
            "seniority_mix": {"first_lien": first_lien}, "industry_mix": ind, "geo_mix": {},
            "spread_bps": {"p10": 400, "p50": 550, "p90": 700, "n": 90}, "tenor_years": {"p50": None, "n": 0}}


def test_cre_ranking_prefers_matching_property_and_size():
    boxes = [
        mreit("GOOD", 10e6, 30e6, 80e6, {"multifamily": 0.5, "office": 0.2}, {"CA": 0.2, "TX": 0.1}),
        mreit("OFFICE", 10e6, 30e6, 80e6, {"office": 0.9, "multifamily": 0.02}, {"NY": 0.8}),
        mreit("BIG", 100e6, 250e6, 500e6, {"multifamily": 0.5}, {"CA": 0.2}),
    ]
    deal = dict(type="cre_bridge", size=25e6, property="multifamily", state="CA")
    res = score.rank(deal, boxes)
    assert [r["ticker"] for r in res][0] == "GOOD"
    assert res[0]["score"] > res[1]["score"] > 0
    assert "inside p10-p90" in res[0]["reason"] and "50% of its book is multifamily" in res[0]["reason"]
    assert res[-1]["ticker"] in ("BIG", "OFFICE")


def test_family_gating_and_ranges():
    boxes = [mreit("R", 1e6, 5e6, 9e6, {"multifamily": 1.0}, {"CA": 1.0}), bdc_box("B", 8e6, {"Software": 0.4}, 0.8)]
    cre = score.rank(dict(type="cre_bridge", size=5e6, property="multifamily"), boxes)
    corp = score.rank(dict(type="corporate_growth", size=8e6, industry="software"), boxes)
    assert [r["ticker"] for r in cre] == ["R"] and [r["ticker"] for r in corp] == ["B"]
    for r in cre + corp:
        assert 0 <= r["score"] <= 100


def test_size_score_outside_range_is_lower():
    d = {"p10": 10e6, "p50": 30e6, "p90": 80e6}
    inside, _ = score.size_score(30e6, d)
    out, txt = score.size_score(400e6, d)
    assert inside == 1.0 and out < 0.3 and "above p90" in txt
    none, _ = score.size_score(5e6, {})
    assert none is None


def test_industry_synonyms_and_missing_data_penalty():
    full = bdc_box("A", 8e6, {"Application Software": 0.3}, 0.8)
    thin = bdc_box("B", 8e6, {}, 0.8)
    deal = dict(type="corporate_growth", size=8e6, industry="software")
    ra, rb = score.score_lender(deal, full), score.score_lender(deal, thin)
    assert ra["score"] > rb["score"] and rb["coverage"] < ra["coverage"]


def test_drift_flags_mix_size_and_new_entrants():
    old = mreit("X", 1e6, 20e6, 50e6, {"office": 0.30, "multifamily": 0.70}, {"NY": 0.5})
    new = mreit("X", 1e6, 30e6, 50e6, {"office": 0.20, "multifamily": 0.70, "retail": 0.10}, {"NY": 0.5}, "2026-12-31")
    flags = drift.lender_drift(old, new)
    text = " | ".join(flags)
    assert "office loans fell from 30.0% to 20.0%" in text
    assert "median loan size up 50%" in text
    assert "new property type entered: retail" in text
    assert not drift.lender_drift(old, old)
