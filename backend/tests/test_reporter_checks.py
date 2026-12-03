from app.agents.reporter.checks import (
    check_data_conflicts,
    check_dropped_cheapest,
    check_estimate,
    check_finance,
    check_photo_requests,
)
from app.agents.state import PropertyFeatures, RentEstimate

GOOD = RentEstimate(low=15000, high=18000, point=16500, confidence=0.7)


def test_estimate_ok():
    assert check_estimate(GOOD, "approve", 1, 2)["passed"]


def test_estimate_missing_goes_to_pending():
    result = check_estimate(None, None, 0, 2)
    assert not result["passed"] and "pending" in result


def test_estimate_low_confidence_is_flagged_not_rerun():
    low = GOOD.model_copy(update={"confidence": 0.3})
    result = check_estimate(low, "approve", 0, 2)
    assert not result["passed"]
    assert "gap" not in result


def test_critic_hit_limit_without_approve_is_low_confidence():
    result = check_estimate(GOOD, "redo_market", 2, 2)
    assert not result["passed"] and "退回 2 次" in result["note"]


def test_critic_escalate_before_limit_is_low_confidence():
    result = check_estimate(GOOD, "escalate", 1, 2)
    assert not result["passed"] and "未放行" in result["note"]


def test_estimate_accepts_dict():
    assert check_estimate(GOOD.model_dump(), "approve", 0, 2)["passed"]


def _accept_drop(listing_id):
    return {"sender": "finance", "performative": "accept", "content": {"drop": listing_id}}


def test_dropped_cheapest_is_contradiction():
    ranking = [{"listing_id": "A", "total_ntd": 15000}, {"listing_id": "B", "total_ntd": 18000}]
    result = check_dropped_cheapest([_accept_drop("A")], ranking)
    assert not result["passed"] and "A" in result["pending"]


def test_dropped_not_cheapest_passes():
    ranking = [{"listing_id": "A", "total_ntd": 15000}, {"listing_id": "B", "total_ntd": 18000}]
    assert check_dropped_cheapest([_accept_drop("B")], ranking)["passed"]


def test_rejected_drop_is_not_counted():
    reject = {"sender": "finance", "performative": "reject", "content": {"drop": "A"}}
    assert check_dropped_cheapest([reject], [{"listing_id": "A", "total_ntd": 1}])["passed"]


def test_data_conflicts_all_pending():
    results = check_data_conflicts(["租金 19,000 vs 20,000", "電梯 有 vs 無"])
    assert len(results) == 2 and all("pending" in r for r in results)


def test_photo_request_becomes_estimate_gap():
    features = PropertyFeatures(warnings=["請補熱水器照片", "照片 3 疑似過度修圖"])
    results = check_photo_requests(features)
    assert len(results) == 1
    assert results[0]["gap"]["agent"] == "estimate"


def test_finance_missing_is_pending_not_gap():
    result = check_finance(None, None)
    assert "pending" in result and "gap" not in result


def test_finance_missing_commute_is_gap():
    result = check_finance({"monthly_cost": {"commute_ntd": None}}, None)
    assert result["gap"]["agent"] == "finance"


def test_finance_commute_known_passes():
    result = check_finance(
        {"monthly_cost": {"commute_ntd": None}}, {"commute_address": "台北市信義區"}
    )
    assert result["passed"]
