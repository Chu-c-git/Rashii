"""Critic 規則與判定邏輯的測試：自己造有問題的估價，確認 Critic 退回給對的人。"""

from datetime import date

from app.agents.critic.node import MAX_REVISIONS, critic_node
from app.agents.critic.rules import (
    check_cited_comparables,
    check_cited_features,
    check_comparable_count,
    check_price_order,
    check_width_vs_confidence,
)
from app.agents.state import Comparable, FieldEvidence, PropertyFeatures, RentEstimate

# ---------- 測試資料 ----------


def make_features(building_conf=0.8, renovation_value="一般") -> PropertyFeatures:
    return PropertyFeatures(
        building_type=FieldEvidence(value="公寓", confidence=building_conf),
        renovation_level=FieldEvidence(value=renovation_value, confidence=0.8),
    )


def make_comparables(n=5) -> list[Comparable]:
    return [
        Comparable(id=f"c{i}", source="實價登錄", rent=16000, deal_date=date(2026, 6, 1))
        for i in range(n)
    ]


def make_estimate(**overrides) -> RentEstimate:
    data = dict(
        low=15000,
        high=17000,
        point=16000,
        confidence=0.6,
        cited_features=["building_type", "renovation_level"],
        cited_comparables=["c0", "c1"],
    )
    data.update(overrides)
    return RentEstimate(**data)


def make_state(**overrides) -> dict:
    state = {
        "features": make_features(),
        "comparables": make_comparables(),
        "estimate": make_estimate(),
        "revision_count": 0,
    }
    state.update(overrides)
    return state


# ---------- 個別規則 ----------


def test_good_estimate_has_no_issues():
    est = make_estimate()
    assert check_cited_features(est, make_features()) == []
    assert check_cited_comparables(est, make_comparables()) == []
    assert check_comparable_count(make_comparables()) == []
    assert check_price_order(est) == []
    assert check_width_vs_confidence(est) == []


def test_low_confidence_feature_blames_spatial():
    issues = check_cited_features(make_estimate(), make_features(building_conf=0.3))
    assert [i.target for i in issues] == ["features"]
    assert "building_type" in issues[0].message


def test_feature_without_value_blames_spatial():
    issues = check_cited_features(make_estimate(), make_features(renovation_value=None))
    assert [i.target for i in issues] == ["features"]


def test_citing_nonexistent_feature_blames_market():
    issues = check_cited_features(make_estimate(cited_features=["pool"]), make_features())
    assert [i.target for i in issues] == ["market"]


def test_citing_nonexistent_comparable_blames_market():
    issues = check_cited_comparables(
        make_estimate(cited_comparables=["c0", "ghost"]), make_comparables()
    )
    assert [i.target for i in issues] == ["market"]
    assert "ghost" in issues[0].message


def test_too_few_comparables_blames_market():
    issues = check_comparable_count(make_comparables(3))
    assert [i.target for i in issues] == ["market"]


def test_wrong_price_order_blames_market():
    issues = check_price_order(make_estimate(low=17000, point=16000, high=18000))
    assert [i.target for i in issues] == ["market"]


def test_wide_interval_with_high_confidence_blames_market():
    issues = check_width_vs_confidence(
        make_estimate(low=10000, high=25000, point=16000, confidence=0.9)
    )
    assert [i.target for i in issues] == ["market"]


def test_wide_interval_with_low_confidence_is_fine():
    assert (
        check_width_vs_confidence(make_estimate(low=10000, high=25000, point=16000, confidence=0.4))
        == []
    )


# ---------- critic_node 判定 ----------


def test_critic_approves_good_estimate():
    result = critic_node(make_state())
    assert result["critic_verdict"] == "approve"
    assert result["critic_notes"] == []
    assert "revision_count" not in result


def test_critic_sends_feature_problem_to_spatial():
    result = critic_node(make_state(features=make_features(building_conf=0.3)))
    assert result["critic_verdict"] == "redo_features"
    assert result["revision_count"] == 1


def test_critic_sends_market_problem_to_market():
    result = critic_node(make_state(comparables=make_comparables(3)))
    assert result["critic_verdict"] == "redo_market"
    assert result["revision_count"] == 1


def test_feature_problems_take_priority_over_market():
    result = critic_node(
        make_state(features=make_features(building_conf=0.3), comparables=make_comparables(3))
    )
    assert result["critic_verdict"] == "redo_features"
    assert len(result["critic_notes"]) == 2  # 兩個問題都列出


def test_insufficient_sample_escalates_without_redo():
    result = critic_node(make_state(estimate=make_estimate(insufficient_sample=True)))
    assert result["critic_verdict"] == "escalate"
    assert "revision_count" not in result


def test_missing_estimate_escalates():
    assert critic_node(make_state(estimate=None))["critic_verdict"] == "escalate"


def test_escalates_after_max_revisions():
    result = critic_node(make_state(comparables=make_comparables(3), revision_count=MAX_REVISIONS))
    assert result["critic_verdict"] == "escalate"


def test_escalates_when_no_improvement():
    """上一輪 1 個問題，這一輪還是 1 個 → 沒有改善，停止。"""
    result = critic_node(
        make_state(comparables=make_comparables(3), revision_count=1, critic_issue_count=1)
    )
    assert result["critic_verdict"] == "escalate"
    assert "沒有減少" in result["critic_notes"][0]


def test_keeps_going_when_improving():
    """上一輪 3 個問題，這一輪剩 1 個 → 有改善，繼續退回。"""
    result = critic_node(
        make_state(comparables=make_comparables(3), revision_count=1, critic_issue_count=3)
    )
    assert result["critic_verdict"] == "redo_market"
    assert result["revision_count"] == 2


def test_accepts_plain_dict_input_like_studio():
    """LangGraph Studio 手動輸入時欄位是 dict，Critic 也要能處理。"""
    state = {
        "features": make_features().model_dump(),
        "comparables": [c.model_dump() for c in make_comparables()],
        "estimate": make_estimate().model_dump(),
        "revision_count": 0,
    }
    assert critic_node(state)["critic_verdict"] == "approve"


def test_first_review_ignores_leftover_issue_count():
    """第一次審查（還沒退回過）不應拿殘留的 critic_issue_count 判斷「沒有改善」。"""
    result = critic_node(
        make_state(features=make_features(building_conf=0.3), critic_issue_count=0)
    )
    assert result["critic_verdict"] == "redo_features"


# ---------- 結構化回傳 critic_feedback ----------


def test_feedback_codes_for_each_rule():
    assert [i.code for i in check_cited_features(make_estimate(), make_features(0.3))] == [
        "low_feature_confidence"
    ]
    assert [
        i.code for i in check_cited_features(make_estimate(), make_features(renovation_value=None))
    ] == ["missing_feature_value"]
    assert [
        i.code
        for i in check_cited_features(make_estimate(cited_features=["pool"]), make_features())
    ] == ["unknown_feature"]
    assert [i.code for i in check_comparable_count(make_comparables(3))] == ["too_few_comparables"]
    assert [i.code for i in check_price_order(make_estimate(low=17000))] == ["price_order"]
    assert [
        i.code
        for i in check_width_vs_confidence(
            make_estimate(low=10000, high=25000, point=16000, confidence=0.9)
        )
    ] == ["width_confidence_mismatch"]


def test_feedback_carries_field_and_comparable_ids():
    feature_issue = check_cited_features(make_estimate(), make_features(building_conf=0.3))[0]
    assert feature_issue.field == "building_type"

    comp_issue = check_cited_comparables(
        make_estimate(cited_comparables=["c0", "ghost"]), make_comparables()
    )[0]
    assert comp_issue.code == "unknown_comparable"
    assert comp_issue.comparable_ids == ["ghost"]


def test_critic_outputs_feedback_matching_notes():
    result = critic_node(
        make_state(features=make_features(building_conf=0.3), comparables=make_comparables(3))
    )
    feedback = result["critic_feedback"]
    assert [i.target for i in feedback] == ["features", "market"]
    assert [i.code for i in feedback] == ["low_feature_confidence", "too_few_comparables"]
    assert [i.message for i in feedback] == result["critic_notes"]


def test_approve_has_empty_feedback():
    assert critic_node(make_state())["critic_feedback"] == []
