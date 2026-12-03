"""排序／敏感度所需的純函數測試（金額單位：元/月）。"""

import pytest

from app.tools.ranking import rank_by_cost, rank_displacement, ranking_cost, scale_value, top_gap


def test_ranking_cost_adds_net_and_commute() -> None:
    assert ranking_cost(12450.7, 300.5) == 12751.2


def test_ranking_cost_zero_commute() -> None:
    assert ranking_cost(12450.7, 0.0) == 12450.7


def test_ranking_cost_none_net_returns_none() -> None:
    assert ranking_cost(None, 300.0) is None


def test_ranking_cost_negative_commute_raises() -> None:
    with pytest.raises(ValueError):
        ranking_cost(100.0, -1.0)


def test_rank_by_cost_ascending_excludes_none_and_keeps_input_order_on_ties() -> None:
    costs = [("a", 3.0), ("b", None), ("c", 1.0), ("d", 3.0)]
    assert rank_by_cost(costs) == ["c", "a", "d"]


def test_rank_by_cost_empty() -> None:
    assert rank_by_cost([]) == []


def test_rank_displacement_identical_is_zero() -> None:
    assert rank_displacement(["a", "b", "c"], ["a", "b", "c"]) == 0


def test_rank_displacement_adjacent_swap() -> None:
    assert rank_displacement(["a", "b", "c"], ["b", "a", "c"]) == 2


def test_rank_displacement_full_reverse() -> None:
    assert rank_displacement(["a", "b", "c"], ["c", "b", "a"]) == 4


def test_rank_displacement_ignores_ids_missing_from_one_side() -> None:
    assert rank_displacement(["a", "b"], ["b", "a", "x"]) == 2


def test_scale_value() -> None:
    assert scale_value(100.0, 1.5) == 150.0
    assert scale_value(33.0, 0.5) == 16.5
    assert scale_value(0.0, 2.0) == 0.0


def test_scale_value_negative_factor_raises() -> None:
    with pytest.raises(ValueError):
        scale_value(100.0, -0.1)


def test_top_gap_between_first_and_second() -> None:
    costs = {"x": 11015.1, "y": 11000.0, "z": None}
    assert top_gap(costs, ["y", "x"]) == 15.1


def test_top_gap_needs_two_ranked_items() -> None:
    assert top_gap({"y": 11000.0}, ["y"]) is None
    assert top_gap({}, []) is None
