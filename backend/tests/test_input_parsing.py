import pytest

from app.tools.input_parsing import is_negotiable, parse_fee_ntd, parse_rent_ntd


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
        ("一萬八", 18000),
        ("一萬八千", 18000),
        ("一萬八千五百", 18500),
        ("一萬八千五", 18500),
        ("一萬零八百", 10800),
        ("兩萬", 20000),
        ("八千五", 8500),
        ("九千元", 9000),
        ("一万八", 18000),
        ("1萬8", 18000),
        ("1萬8千", 18000),
        ("1萬8000", 18000),
        ("一八〇〇〇", 18000),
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
        "1萬80",  # 可能是 18000 或 10080，不猜
        "1.8萬5",
        "一萬零八",  # 10008 或 10800，不猜
        "萬",
        "元",
        "0萬",
        "負一萬",
        "一萬八左右",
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


@pytest.mark.parametrize("value", ["面議", " 面 議 ", "租金面議", "電洽"])
def test_is_negotiable(value):
    assert is_negotiable(value)
    assert parse_rent_ntd(value) is None


@pytest.mark.parametrize("value", [None, "", 0, "18000", "18000可議"])
def test_is_not_negotiable(value):
    assert not is_negotiable(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, 0),
        (0.0, 0),
        ("0", 0),
        ("0元", 0),
        ("無", 0),
        ("沒有", 0),
        ("免", 0),
        ("免管理費", 0),
        ("2,477元/月", 2477),
        ("511元/月", 511),
        (800, 800),
        (None, None),
        (-100, None),
        ("-", None),
        ("仲介: 高先生", None),
        (True, None),
        ("abc", None),
        ("", None),
    ],
)
def test_parse_fee_ntd(value, expected):
    assert parse_fee_ntd(value) == expected
