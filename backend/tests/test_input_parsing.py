import pytest

from app.tools.input_parsing import parse_rent_ntd


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (18000, 18000),
        (18000.0, 18000),
        ("18000", 18000),
        ("18,000", 18000),
        ("１８０００", 18000),  # 全形數字
        ("１８，０００", 18000),  # 全形逗號
        ("1.8萬", 18000),
        ("2 萬", 20000),
        ("1.13萬", 11300),  # 浮點誤差不可變成 11299
        ("NT$18,000", 18000),
        ("18,000 元/月", 18000),
        ("1", 1),  # 邊界：最小的正整數
    ],
)
def test_parse_rent_ntd_valid(value, expected):
    assert parse_rent_ntd(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "  ",
        0,
        "0",
        -5,
        "-5",
        "18,00",  # 千分位位置不對，可能少打一碼，不猜
        "1萬8",  # 口語省略，不猜
        "一萬八",
        "18000.5",
        "15000~18000",
        "面議",
        True,
        float("nan"),
        float("inf"),
        [18000],
    ],
)
def test_parse_rent_ntd_invalid(value):
    assert parse_rent_ntd(value) is None
