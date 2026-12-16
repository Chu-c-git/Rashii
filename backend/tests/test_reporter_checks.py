import pytest

from app.agents.reporter.checks import (
    check_commute,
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


def _blocked(missing, errors=None, minutes=25):
    """總額算不出來的財務輸出；missing 是 finance_results[0].missing_info。"""
    result = _finance(minutes=minutes, net_total=None)
    result["finance_results"][0]["missing_info"] = missing
    result["finance_results"][0]["errors"] = errors or []
    return result


@pytest.mark.parametrize("finance_result", [None, {}, {"monthly_cost": None}, {"monthly_cost": {}}])
def test_finance_empty_is_not_passed_and_pending_without_question(finance_result):
    result = check_finance(finance_result, {"commute_address": "信義區"})
    assert not result["passed"]
    assert result["pending"] == "每月真實成本尚未試算"
    assert "gap" not in result
    # 沒有成本資料時也不問通勤地址（問了也用不到）
    assert check_commute(finance_result, None) is None


def test_finance_total_ok_passes():
    result = check_finance(_finance(), None)
    assert result["passed"] and "gap" not in result and "pending" not in result


def test_finance_only_mgmt_fee_missing_asks_for_it_without_pending():
    result = check_finance(_blocked(["subsidy.x", "cost.mgmt_fee_monthly"]), None)
    assert not result["passed"] and "pending" not in result
    gap = result["gap"]
    assert (gap["agent"], gap["field"], gap["key"]) == (
        "finance",
        "user_profile",
        "mgmt_fee_monthly",
    )
    assert "管理費" in gap["question"] and "0" in gap["question"]


def test_finance_mgmt_fee_supplied_but_still_blocked_is_pending_not_gap():
    result = check_finance(_blocked(["cost.mgmt_fee_monthly"]), {"mgmt_fee_monthly": 0})
    assert "gap" not in result and "管理費" in result["pending"]


def test_finance_other_blockers_are_named_in_pending():
    result = check_finance(
        _blocked(["cost.mgmt_fee_monthly", "cost.monthly_water_bill", "subsidy.status"]), None
    )
    assert "gap" not in result
    assert "管理費" in result["pending"] and "水費" in result["pending"]
    assert "補貼" not in result["pending"] and "電費" not in result["pending"]


def test_finance_errors_say_calculation_failed():
    result = check_finance(_blocked(["cost.mgmt_fee_monthly"], errors=["rent: 不可為負"]), None)
    assert "gap" not in result and "計算失敗" in result["pending"]


def test_finance_without_missing_info_gives_generic_pending_without_subsidy():
    result = check_finance(_finance(net_total=None), None)
    assert "gap" not in result and "補貼" not in result["pending"]
    assert not result["passed"] and "已試算" not in result["note"]


def test_commute_no_minutes_and_no_address_asks_commute_time():
    result = check_commute(_finance(), None)
    assert not result["passed"] and result["check"] == "通勤時間"
    assert result["gap"]["agent"] == "finance" and result["gap"]["key"] == "commute_address"
    assert "通勤時間" in result["gap"]["question"] and "成本" not in result["gap"]["question"]
    assert "pending" not in result


def test_commute_address_given_but_minutes_unresolved_is_pending_not_gap():
    result = check_commute(_finance(), {"commute_address": "不存在的地址"})
    assert not result["passed"]
    assert "gap" not in result
    assert "無法解析" in result["pending"]


def test_commute_minutes_known_passes_and_mentions_minutes():
    result = check_commute(_finance(minutes=25), None)
    assert result["passed"]
    assert "25 分鐘" in result["note"]
    assert "pending" not in result and "gap" not in result


def test_commute_ntd_is_no_longer_used():
    """通勤只算時間，commute_ntd 有值也不代表通勤已算。"""
    assert "gap" in check_commute(_finance(commute_ntd=600), None)


@pytest.mark.parametrize("results", [None, [], [None], "x", [{"commute_one_way_minutes": True}]])
def test_malformed_finance_results_do_not_crash(results):
    finance = {"monthly_cost": {"net_total_ntd": 1}, "finance_results": results}
    assert "gap" in check_commute(finance, None)
    assert check_finance(finance, None)["passed"]
    blocked = {"monthly_cost": {"net_total_ntd": None}, "finance_results": results}
    assert not check_finance(blocked, None)["passed"]
