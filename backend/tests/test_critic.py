"""Critic 規則與判定邏輯的測試：自己造有問題的估價，確認 Critic 退回給對的人。"""

from datetime import date

from app.agents.critic.node import MAX_REVISIONS, critic_node
from app.agents.critic.rules import (
    check_cited_comparables,
    check_cited_features,
    check_comparable_count,
    check_dispersion,
    check_price_order,
    check_width_vs_confidence,
)
from app.agents.state import Comparable, FieldEvidence, PropertyFeatures, RentEstimate
from app.agents.thresholds import WIDE_INTERVAL_MAX_CONFIDENCE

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


# ---------- 離散度（#19 N6）----------


def _comp(cid, rent, area, room_type=None):
    return Comparable(id=cid, source="實價登錄", rent=rent, area_ping=area, room_type=room_type)


def _n6_comparables():
    return [
        _comp("a", 11000, 6.0),
        _comp("b", 12200, 7.0),
        _comp("c", 13000, 8.0),
        _comp("d", 13999, 9.5),
        _comp("e", 29000, 28.0),
        _comp("f", 35000, 32.0),
    ]


def test_dispersion_flags_whole_floor_mixed_into_suites():
    """6 坪套房的案例混入 28、32 坪整層住家 → 列出這兩筆離群案例。"""
    issues = check_dispersion(_n6_comparables())
    assert [i.code for i in issues] == ["high_dispersion"]
    assert issues[0].target == "market"
    assert issues[0].comparable_ids == ["e", "f"]


def test_dispersion_ok_for_similar_comparables():
    comps = [_comp(f"c{i}", 9000 + i * 150, 7.0 + i * 0.3) for i in range(6)]
    assert check_dispersion(comps) == []


def test_dispersion_uses_area_even_when_rent_looks_normal():
    """租金接近但坪數差很多（例如雅房混入整層）也算離散度過高。"""
    comps = [_comp("a", 10000, 6.0), _comp("b", 10500, 7.0), _comp("c", 11000, 25.0)]
    assert check_dispersion(comps)[0].comparable_ids == ["c"]


def test_dispersion_skipped_with_too_few_comparables():
    assert check_dispersion([_comp("a", 10000, 6.0), _comp("b", 30000, 30.0)]) == []


def test_critic_redo_market_on_high_dispersion_even_with_low_confidence():
    """#19 N6：信心很低時寬區間規則不觸發，但離散度規則仍應退回市場分析。"""
    est = make_estimate(
        low=11000,
        point=13999,
        high=35000,
        confidence=0.2,
        cited_features=["renovation_level"],
        cited_comparables=["a", "b"],
    )
    result = critic_node(make_state(comparables=_n6_comparables(), estimate=est))
    assert result["critic_verdict"] == "redo_market"
    assert [i.code for i in result["critic_feedback"]] == ["high_dispersion"]


# ---------- 重複低信心欄位（#19 C2）----------


def _prev_low(field):
    return [
        {
            "target": "features",
            "code": "low_feature_confidence",
            "field": field,
            "message": f"特徵「{field}」信心不足",
        }
    ]


def test_repeated_low_confidence_field_escalates_with_clear_reason():
    """building_type 上一輪已點名、重看後仍低信心 → 不再退回，註明需使用者補照。"""
    result = critic_node(
        make_state(
            features=make_features(building_conf=0.3),
            revision_count=1,
            critic_issue_count=1,
            critic_feedback=_prev_low("building_type"),
        )
    )
    assert result["critic_verdict"] == "escalate"
    assert "building_type" in result["critic_notes"][0]
    assert "需使用者確認或補照" in result["critic_notes"][0]
    assert "revision_count" not in result


def test_repeated_field_plus_market_problem_redoes_market_not_spatial():
    """重複欄位以外還有市場問題 → 退回市場分析，不再為該欄位退回空間鑑識。"""
    result = critic_node(
        make_state(
            features=make_features(building_conf=0.3),
            comparables=make_comparables(3),
            revision_count=1,
            critic_issue_count=3,
            critic_feedback=_prev_low("building_type"),
        )
    )
    assert result["critic_verdict"] == "redo_market"
    assert "需使用者確認或補照" in result["critic_notes"][0]


def test_newly_low_field_still_redoes_features():
    """上一輪點名的是別的欄位，本輪新出現的低信心欄位仍照常退回空間鑑識。"""
    result = critic_node(
        make_state(
            features=make_features(building_conf=0.3),
            revision_count=1,
            critic_issue_count=2,
            critic_feedback=_prev_low("renovation_level"),
        )
    )
    assert result["critic_verdict"] == "redo_features"


def test_first_round_ignores_leftover_feedback():
    """第一次審查（revision_count = 0）不看殘留的 critic_feedback。"""
    result = critic_node(
        make_state(
            features=make_features(building_conf=0.3),
            critic_feedback=_prev_low("building_type"),
        )
    )
    assert result["critic_verdict"] == "redo_features"


def test_dispersion_flags_mixed_room_types_even_with_moderate_numbers():
    """租金、坪數差距都沒到門檻，但套房裡混進整層住家 → 仍視為離散度過高。"""
    comps = [
        _comp("a", 12000, 8.0, "獨立套房"),
        _comp("b", 12500, 8.5, "獨立套房"),
        _comp("c", 13000, 9.0, "分租套房"),
        _comp("d", 13500, 9.0, "獨立套房"),
        _comp("e", 18000, 14.0, "整層住家"),
    ]
    issues = check_dispersion(comps)
    assert issues[0].comparable_ids == ["e"]
    assert "房型不同" in issues[0].message


def test_dispersion_tolerates_normal_spread_within_same_room_type():
    """依資料庫校正：同房型案例租金差到 2 倍屬於正常範圍，不應退回。"""
    comps = [
        _comp("a", 8000, 6.0, "獨立套房"),
        _comp("b", 10000, 7.0, "獨立套房"),
        _comp("c", 12000, 8.0, "獨立套房"),
        _comp("d", 14000, 9.0, "獨立套房"),
        _comp("e", 16000, 10.0, "獨立套房"),
    ]
    assert check_dispersion(comps) == []


def test_dispersion_ignores_missing_room_types():
    """房型沒填的案例不參與房型判斷，只看數字。"""
    comps = [
        _comp("a", 12000, 8.0, "獨立套房"),
        _comp("b", 12500, 8.5),
        _comp("c", 13000, 9.0),
        _comp("d", 13500, 9.0, "獨立套房"),
    ]
    assert check_dispersion(comps) == []


def test_wide_interval_confidence_at_cap_passes_and_above_is_flagged():
    wide = {"low": 10000, "high": 25000, "point": 16000}
    assert (
        check_width_vs_confidence(make_estimate(confidence=WIDE_INTERVAL_MAX_CONFIDENCE, **wide))
        == []
    )
    flagged = check_width_vs_confidence(
        make_estimate(confidence=WIDE_INTERVAL_MAX_CONFIDENCE + 0.01, **wide)
    )
    assert [i.code for i in flagged] == ["width_confidence_mismatch"]
