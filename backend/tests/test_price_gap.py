import pytest

from app.tools.price_gap import price_gap


def test_above_high_is_overpriced():
    result = price_gap(19000, 15000, 18000)
    assert result.label == "開價偏高"
    assert result.gap_pct == 5.6  # (19000-18000)/18000 = 5.56%


def test_below_low_is_underpriced():
    result = price_gap(12000, 15000, 18000)
    assert result.label == "開價偏低"
    assert result.gap_pct == 20.0


@pytest.mark.parametrize("asking", [15000, 16500, 18000])
def test_within_range_is_fair(asking):
    assert price_gap(asking, 15000, 18000).label == "開價合理"
    assert price_gap(asking, 15000, 18000).gap_pct == 0.0


def test_invalid_range_raises():
    with pytest.raises(ValueError):
        price_gap(16000, 18000, 15000)
    with pytest.raises(ValueError):
        price_gap(0, 15000, 18000)
