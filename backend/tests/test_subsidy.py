"""台北市學生租屋補貼試算測試（單月查表，受實際月租金約束）。"""

import pytest

from app.tools.subsidy import SubsidyResult, calculate_student_subsidy


def _calc(**overrides):
    params = {
        "monthly_rent": 15000.0,
        "student_category": "general",
        "city": "台北市",
        "is_taipei_registered": True,
        "is_self_reported_rooftop": False,
    }
    params.update(overrides)
    return calculate_student_subsidy(**params)


@pytest.mark.parametrize(
    ("category", "registered", "expected"),
    [
        ("general", True, 4600.0),  # 3600 + 1000
        ("general", False, 3600.0),
        ("social_disadvantaged", True, 7000.0),  # 6000 + 1000
        ("social_disadvantaged", False, 6000.0),
        ("economic_disadvantaged", True, 8000.0),  # 7000 + 1000
        ("economic_disadvantaged", False, 7000.0),
    ],
)
def test_category_lookup_with_taipei_bonus(
    category: str, registered: bool, expected: float
) -> None:
    result = _calc(student_category=category, is_taipei_registered=registered)
    assert isinstance(result, SubsidyResult)
    assert result.monthly_amount == expected
    assert result.eligible is True
    assert result.missing_info == []


@pytest.mark.parametrize("city", ["台北市", "臺北市", " 臺北市 "])
def test_city_normalization_accepts_both_characters(city: str) -> None:
    assert _calc(city=city).monthly_amount == 4600.0


def test_no_bonus_when_renting_outside_taipei() -> None:
    assert _calc(city="新北市", is_taipei_registered=True).monthly_amount == 3600.0


def test_subsidy_capped_by_actual_rent() -> None:
    assert _calc(monthly_rent=3000.0).monthly_amount == 3000.0


def test_subsidy_rounded_to_one_decimal() -> None:
    assert _calc(monthly_rent=4000.26).monthly_amount == 4000.3


def test_zero_rent_gives_zero_subsidy() -> None:
    assert _calc(monthly_rent=0.0).monthly_amount == 0.0


# ---- 頂樓加蓋 ----
def test_rooftop_true_means_no_subsidy() -> None:
    result = _calc(is_self_reported_rooftop=True)
    assert result.eligible is False
    assert result.monthly_amount == 0.0
    assert result.reasons  # 需說明原因
    assert result.missing_info == []


def test_rooftop_true_takes_priority_over_missing_info() -> None:
    result = _calc(is_self_reported_rooftop=True, student_category=None, monthly_rent=None)
    assert result.eligible is False
    assert result.monthly_amount == 0.0
    assert result.missing_info == []


# ---- 缺漏 ----
def test_missing_category_is_zero_with_missing_info() -> None:
    result = _calc(student_category=None)
    assert result.eligible is None
    assert result.monthly_amount == 0.0
    assert result.missing_info == ["student_category"]


def test_missing_rooftop_flag_marks_missing() -> None:
    result = _calc(is_self_reported_rooftop=None)
    assert result.eligible is None
    assert result.monthly_amount == 0.0
    assert result.missing_info == ["is_self_reported_rooftop"]


def test_multiple_missing_fields_listed_in_order() -> None:
    result = _calc(
        monthly_rent=None,
        student_category=None,
        city=None,
        is_taipei_registered=None,
        is_self_reported_rooftop=None,
    )
    assert result.monthly_amount == 0.0
    assert result.missing_info == [
        "monthly_rent",
        "student_category",
        "city",
        "is_taipei_registered",
        "is_self_reported_rooftop",
    ]


def test_invalid_category_raises() -> None:
    with pytest.raises(ValueError):
        _calc(student_category="unknown")


def test_negative_rent_raises() -> None:
    with pytest.raises(ValueError):
        _calc(monthly_rent=-1.0)
