"""報告彙整節點：build_report 的價格判斷與 apply_answer（不經過總控圖）。"""

import pytest

from app.agents.reporter.node import build_report, run_checks
from app.agents.state import Listing, RentEstimate


def _report(estimate, asking=20000):
    state = {"listing": Listing(source="user", rent_ntd=asking), "estimate": estimate}
    return build_report(state, [], [])


def test_wide_low_confidence_estimate_is_not_called_fair():
    estimate = RentEstimate(low=11000, high=35000, point=13999, confidence=0.2)
    report = _report(estimate)
    assert report["verdict"]["label"] == "資料不足以判斷"
    assert report["price"]["gap_pct"] == 0.0
    assert report["price"]["point_gap_pct"] == 42.9


def test_reliable_estimate_still_gets_normal_label():
    estimate = RentEstimate(low=15000, high=18000, point=16500, confidence=0.7)
    report = _report(estimate, asking=19000)
    assert report["verdict"]["label"] == "開價偏高"
    assert report["price"]["point_gap_pct"] == 15.2


@pytest.mark.parametrize(
    "estimate",
    [
        {"low": 15000, "high": 18000, "point": None, "confidence": 0.7},
        {"low": 15000, "high": 18000, "point": 0, "confidence": 0.7},
        {"low": 18000, "high": 15000, "point": 16500, "confidence": 0.7},
        {"low": None, "high": 18000, "point": 16500, "confidence": 0.7},
        {"low": 15000, "high": 18000, "point": 16500, "confidence": None},
    ],
)
def test_bad_estimate_values_do_not_crash_report(estimate):
    report = _report(estimate)
    assert report["disclaimer"]
    if report["price"] is None:
        assert report["verdict"]["label"] == "無法判斷"
    else:  # confidence 缺漏視為 0：照出數字但不判斷
        assert report["verdict"]["label"] == "資料不足以判斷"


def test_dropped_cheapest_reads_real_finance_ranking_key():
    """報告彙整要讀 FinanceResult 的 finance_ranking（不是舊的 ranking）。"""
    state = {
        "task_plan": ["scheduler"],
        "schedule_result": {
            "agent_messages": [
                {"sender": "finance", "performative": "accept", "content": {"drop": "A"}}
            ]
        },
        "finance_result": {
            "monthly_cost": {"net_total_ntd": 15000},
            "finance_results": [{"commute_one_way_minutes": 20}],
            "finance_ranking": [
                {"listing_id": "A", "total_ntd": 15000},
                {"listing_id": "B", "total_ntd": 18000},
            ],
        },
    }
    check = next(c for c in run_checks(state) if c["check"] == "行程剔除的物件是否最划算")
    assert not check["passed"] and "A" in check["pending"]
