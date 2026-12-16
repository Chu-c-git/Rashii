import pytest

from app.agents.reporter.checks import LOW_CONFIDENCE
from app.tools.price_gap import MAX_INTERVAL_WIDTH_RATIO, price_gap

# 區間 15000～18000、點估計 16500：寬度比 0.18，信心 0.7，估價可靠
RANGE = (15000, 18000, 16500, 0.7)


def test_above_high_is_overpriced():
    result = price_gap(19000, *RANGE)
    assert result.label == "開價偏高"
    assert result.gap_pct == 5.6  # (19000-18000)/18000 = 5.56%


def test_below_low_is_underpriced():
    result = price_gap(12000, *RANGE)
    assert result.label == "開價偏低"
    assert result.gap_pct == 20.0


@pytest.mark.parametrize("asking", [15000, 16500, 18000])
def test_within_range_is_fair(asking):
    assert price_gap(asking, *RANGE).label == "開價合理"
    assert price_gap(asking, *RANGE).gap_pct == 0.0


def test_point_gap_pct_is_signed_versus_point_estimate():
    assert price_gap(20000, 11000, 35000, 13999, 0.2).point_gap_pct == 42.9
    assert price_gap(15000, *RANGE).point_gap_pct == -9.1
    assert price_gap(16500, *RANGE).point_gap_pct == 0.0


def test_low_confidence_in_range_is_insufficient():
    """591 實測：區間 11,000～35,000、信心 0.2，開價 20,000 不能判合理。"""
    result = price_gap(20000, 11000, 35000, 13999, 0.2)
    assert result.label == "資料不足以判斷"


def test_confidence_threshold_is_inclusive_of_low_confidence_value():
    assert price_gap(16500, 15000, 18000, 16500, LOW_CONFIDENCE).label == "開價合理"
    assert price_gap(16500, 15000, 18000, 16500, LOW_CONFIDENCE - 0.01).label == "資料不足以判斷"


def test_wide_interval_is_insufficient_even_with_high_confidence():
    point = 10000
    wide_high = int(point * (1 + MAX_INTERVAL_WIDTH_RATIO)) + 1  # 寬度比略高於門檻
    assert price_gap(10000, point, wide_high, point, 0.9).label == "資料不足以判斷"
    ok_high = int(point * (1 + MAX_INTERVAL_WIDTH_RATIO))  # 剛好等於門檻，不算過寬
    assert price_gap(10000, point, ok_high, point, 0.9).label == "開價合理"


def test_insufficient_label_keeps_gap_numbers():
    result = price_gap(40000, 11000, 35000, 13999, 0.2)
    assert result.label == "資料不足以判斷"
    assert result.gap_pct == 14.3


def test_nan_confidence_is_insufficient():
    assert price_gap(16500, 15000, 18000, 16500, float("nan")).label == "資料不足以判斷"


def test_invalid_range_raises():
    with pytest.raises(ValueError):
        price_gap(16000, 18000, 15000, 16500, 0.7)
    with pytest.raises(ValueError):
        price_gap(0, *RANGE)
    with pytest.raises(ValueError):
        price_gap(16000, 15000, 18000, 0, 0.7)
