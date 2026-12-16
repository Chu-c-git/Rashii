import pytest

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


def test_wide_interval_note_mentions_confidence_cap_without_changing_result():
    wide = GOOD.model_copy(update={"low": 10000, "high": 25000, "point": 16000, "confidence": 0.65})
    result = check_estimate(wide, "approve", 0, 2)
    assert result["passed"] and "信心上限為 0.65" in result["note"]
    assert "信心上限" not in check_estimate(GOOD, "approve", 0, 2)["note"]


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


def _finance(minutes=None, net_total=19840, **monthly):
    """模擬財務節點輸出：monthly_cost 摘要＋目標物件的通勤分鐘數。"""
    return {
        "monthly_cost": {"net_total_ntd": net_total, "commute_ntd": None, **monthly},
        "finance_results": [{"commute_one_way_minutes": minutes}],
    }


@pytest.mark.parametrize("finance_result", [None, {}, {"monthly_cost": None}, {"monthly_cost": {}}])
def test_finance_empty_is_not_passed_and_pending_without_question(finance_result):
    result = check_finance(finance_result, {"commute_address": "信義區"})
    assert not result["passed"]
    assert result["pending"] == "每月真實成本尚未試算"
    assert "gap" not in result
    # 沒有使用者資料時也不問通勤地址（問了也用不到）
    assert "gap" not in check_finance(finance_result, None)


def test_finance_net_total_missing_is_not_called_done():
    result = check_finance(_finance(minutes=25, net_total=None), None)
    assert not result["passed"]
    assert "已試算" not in result["note"]
    assert "總額不完整" in result["pending"] and "缺漏" in result["pending"]
    assert "gap" not in result


def test_finance_no_minutes_and_no_address_asks_commute_time():
    result = check_finance(_finance(), None)
    assert not result["passed"]
    assert result["gap"]["agent"] == "finance"
    assert "通勤時間" in result["gap"]["question"] and "成本" not in result["gap"]["question"]
    assert "pending" not in result


def test_finance_address_given_but_minutes_unresolved_is_pending_not_gap():
    result = check_finance(_finance(), {"commute_address": "不存在的地址"})
    assert not result["passed"]
    assert "gap" not in result
    assert "無法解析" in result["pending"]


def test_finance_commute_minutes_known_passes_and_mentions_minutes():
    result = check_finance(_finance(minutes=25), None)
    assert result["passed"]
    assert "25 分鐘" in result["note"]
    assert "pending" not in result and "gap" not in result


def test_finance_commute_ntd_is_no_longer_used():
    """通勤只算時間，commute_ntd 有值也不代表通勤已算。"""
    result = check_finance(_finance(commute_ntd=600), None)
    assert "gap" in result


def test_finance_can_carry_pending_and_gap_together():
    result = check_finance(_finance(net_total=None), None)
    assert "pending" in result and "gap" in result


@pytest.mark.parametrize("results", [None, [], [None], "x", [{"commute_one_way_minutes": True}]])
def test_finance_malformed_results_do_not_crash(results):
    result = check_finance({"monthly_cost": {"net_total_ntd": 1}, "finance_results": results}, None)
    assert "gap" in result
