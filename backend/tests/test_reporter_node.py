"""報告彙整節點：build_report 的價格判斷與 apply_answer（不經過總控圖）。"""

import pytest

from app.agents.reporter.node import apply_answer, build_report, run_checks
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


PHOTO_GAP = [{"agent": "estimate", "field": "photos", "question": "請補熱水器照片"}]
PROFILE_GAP = [{"agent": "finance", "field": "user_profile", "question": "請提供通勤地點"}]


@pytest.mark.parametrize(
    "answer",
    [
        {"skip": True},
        {},
        None,
        "不補了",
        {"photos": []},
        {"photos": ["a", "b"]},  # 全是已有的照片
        {"photos": "not-a-list"},
        {"photos": [None, "", "  ", 3]},
    ],
)
def test_apply_answer_photos_without_new_content_is_no_answer(answer):
    assert apply_answer({"photos": ["a", "b"]}, PHOTO_GAP, answer) == {}


def test_apply_answer_photos_adds_only_new_ones():
    updates = apply_answer({"photos": ["a"]}, PHOTO_GAP, {"photos": ["a", "b", "b"]})
    assert updates == {"photos": ["a", "b"]}


@pytest.mark.parametrize(
    "answer",
    [
        {"user_profile": {"commute_address": "信義區"}},  # 與原值相同
        {"user_profile": {"commute_address": " 信義區 "}},  # 只差空白
        {"user_profile": {"commute_address": ""}},
        {"user_profile": {"commute_address": None}},
        {"user_profile": {}},
        {"user_profile": "信義區"},  # 格式不對
        {"user_profile": ["信義區"]},
    ],
)
def test_apply_answer_profile_without_new_value_is_no_answer(answer):
    state = {"user_profile": {"commute_address": "信義區"}}
    assert apply_answer(state, PROFILE_GAP, answer) == {}


def test_apply_answer_profile_new_value_merges_with_existing():
    state = {"user_profile": {"commute_address": "信義區", "budget": 1}}
    answer = {"user_profile": {"commute_address": "內湖區", "budget": 1}}
    updates = apply_answer(state, PROFILE_GAP, answer)
    assert updates == {"user_profile": {"commute_address": "內湖區", "budget": 1}}


def test_apply_answer_ignores_fields_that_were_not_asked():
    assert apply_answer({}, PROFILE_GAP, {"photos": ["new"]}) == {}
    assert apply_answer({}, PHOTO_GAP, {"user_profile": {"commute_address": "x"}}) == {}


def test_apply_answer_accepts_zero_mgmt_fee():
    """0 元管理費是真實答案，不能當成空白。"""
    updates = apply_answer({}, PROFILE_GAP, {"user_profile": {"mgmt_fee_monthly": 0}})
    assert updates == {"user_profile": {"mgmt_fee_monthly": 0}}
    state = {"user_profile": {"mgmt_fee_monthly": 500}}
    assert apply_answer(state, PROFILE_GAP, {"user_profile": {"mgmt_fee_monthly": 0}}) == {
        "user_profile": {"mgmt_fee_monthly": 0}
    }


@pytest.mark.parametrize("fee", [-1, "abc", True, None, ""])
def test_apply_answer_rejects_invalid_mgmt_fee(fee):
    assert apply_answer({}, PROFILE_GAP, {"user_profile": {"mgmt_fee_monthly": fee}}) == {}
