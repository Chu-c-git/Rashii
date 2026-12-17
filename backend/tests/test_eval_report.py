"""eval/report.py 與 eval/arms.py 的純邏輯：用假資料驗證彙整，不連任何服務。"""

import pytest

from eval.arms import Cache, baseline_prompt
from eval.dataset import EvalListing, ListingInputs
from eval.report import build_summary


def make_listing(source_id: str, rent: int, room_type: str = "獨立套房") -> EvalListing:
    inputs = ListingInputs(source_id, "台北市某區某路", 8.0, 5, 10.0, room_type, ["水"], True, [])
    return EvalListing(inputs=inputs, rent_ntd=rent, district="某區", mentions_social_housing=False)


def rec(point, low=None, high=None, **extra):
    est = {
        "low": low or point,
        "point": point,
        "high": high or point,
        "confidence": 0.5,
        "insufficient_sample": False,
    }
    return {"estimate": est, "latency_s": 1.0, **extra}


def test_summary_common_subset_and_critic_effect():
    listings = [make_listing("R1", 10_000), make_listing("R2", 20_000), make_listing("R3", 30_000)]
    records = {
        "A": {"R1": rec(12_000, 9_000, 13_000), "R2": rec(20_000), "R3": rec(33_000)},
        "B": {
            "R1": rec(11_000),
            "R2": {"estimate": None, "error": "x"},
            "R3": rec(36_000),
        },
        "C": {"R1": rec(10_500, sent_back=True), "R2": {"estimate": None}, "R3": rec(36_000)},
    }
    s = build_summary(listings, records)
    assert s["own_usable"]["B"]["n_usable"] == 2 and s["own_usable"]["B"][
        "coverage"
    ] == pytest.approx(2 / 3)
    assert s["common_subset"]["n"] == 2  # R2 在 B、C 沒有可用估價
    assert s["own_usable"]["A"]["mape"] == pytest.approx((0.2 + 0 + 0.1) / 3)
    assert s["common_subset"]["arms"]["A"]["mape"] == pytest.approx((0.2 + 0.1) / 2)
    assert s["critic_effect_vs_b"] == {
        "n_sent_back": 1,
        "smaller": 1,
        "unchanged": 0,
        "larger": 0,
        "not_comparable": 0,
    }
    assert s["errors"]["B"] == ["R2"]
    assert s["paired_bootstrap_mape_diff"]["A_minus_B"]["n"] == 2


def test_summary_can_exclude_listings_for_sensitivity():
    listings = [make_listing("R1", 10_000), make_listing("R2", 20_000)]
    records = {arm: {"R1": rec(10_000), "R2": rec(40_000)} for arm in "ABC"}
    s = build_summary(listings, records, exclude_ids=frozenset({"R2"}))
    assert s["n_listings"] == 1 and s["own_usable"]["A"]["mape"] == 0


def test_inputs_given_to_arms_never_contain_the_rent():
    item = make_listing("R1", 54321)
    listing = item.inputs.to_listing()
    assert listing.rent_ntd is None
    assert "54321" not in baseline_prompt(item.inputs)
    assert "54321" not in listing.model_dump_json()
    assert "rent_ntd" not in item.inputs.langsmith_inputs()


def test_cache_ignores_reads_when_disabled(tmp_path):
    Cache(root=tmp_path).put("x", "1", {"v": 1})
    assert Cache(root=tmp_path).get("x", "1") == {"v": 1}
    assert Cache(use_cache=False, root=tmp_path).get("x", "1") is None
