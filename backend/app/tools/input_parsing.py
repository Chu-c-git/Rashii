"""使用者輸入的解析（純函式）：把各種寫法的金額轉成整數；看不懂就回 None，不猜。"""

import re
import unicodedata
from decimal import Decimal

# 去掉前後的 NT$、元、元/月，中間才是金額
_AFFIX_PATTERN = re.compile(r"(?:NT)?\$?(.+?)(?:元)?(?:/月)?", re.IGNORECASE)
_PLAIN_PATTERN = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?")  # 18000／18,000
# 1.8萬／1萬8千5百／1萬8（口語省略）；「零」只能出現在單位之間，例如 1萬零8百
_UNIT_PATTERN = re.compile(
    r"(?:(\d+(?:\.\d+)?)萬)?(?:0?([1-9])千)?(?:0?([1-9])百)?(?:0?([1-9])十)?([1-9]\d*)?"
)
_UNITS = (10000, 1000, 100, 10)
_CHINESE_DIGITS = str.maketrans("〇零一二兩三四五六七八九万", "001223456789萬")
_NO_FEE = {"0", "0元", "0元/月", "無", "沒有", "免", "免管理費", "無管理費", "沒有管理費"}
_NEGOTIABLE = {"面議", "價格面議", "租金面議", "面洽", "電洽", "洽談"}


def parse_rent_ntd(value: object) -> int | None:
    """把開價轉成正整數（元/月）；空值、0、負數、非整數或無法解析時回傳 None。"""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    affix = _AFFIX_PATTERN.fullmatch(_normalize(str(value)))
    if affix is None:
        return None
    text = affix.group(1).translate(_CHINESE_DIGITS)
    if _PLAIN_PATTERN.fullmatch(text):
        amount = Decimal(text.replace(",", ""))
    else:
        amount = _parse_units(text)
    return int(amount) if amount is not None and amount > 0 and amount == int(amount) else None


def parse_fee_ntd(value: object) -> int | None:
    """把費用（例如管理費）轉成非負整數（元/月）；0、無、沒有、免 都是 0；看不懂回傳 None。"""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    if isinstance(value, str) and _normalize(value) in _NO_FEE:
        return 0
    if isinstance(value, int | float) and value == 0:
        return 0
    return parse_rent_ntd(value)


def is_negotiable(value: object) -> bool:
    """是否為「面議」這類「沒有公開開價」的寫法；應視為沒填，而不是格式錯誤。"""
    return isinstance(value, str) and _normalize(value) in _NEGOTIABLE


def _normalize(text: str) -> str:
    """去空白，並用 NFKC 把全形數字、逗號、＄ 轉半形。"""
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", text))


def _parse_units(text: str) -> Decimal | None:
    """解析帶萬／千／百／十的金額（中文數字須先轉成阿拉伯數字）。"""
    match = _UNIT_PATTERN.fullmatch(text)
    if match is None or not any(match.groups()[:4]):
        return None
    *parts, tail = match.groups()
    if "." in (parts[0] or "") and (any(parts[1:]) or tail):
        return None  # 1.8萬5 這類寫法意思不明
    # 用 Decimal 避免 1.13 × 10000 的浮點誤差
    amount = sum(Decimal(p) * unit for p, unit in zip(parts, _UNITS, strict=True) if p)
    if tail:
        last_unit = min(unit for p, unit in zip(parts, _UNITS, strict=True) if p)
        if len(tail) == 1:
            amount += int(tail) * last_unit // 10  # 口語省略：1萬8 = 18000、8千5 = 8500
        elif len(tail) == len(str(last_unit)) - 1:
            amount += int(tail)  # 1萬8000
        else:
            return None  # 1萬80：看不出是 18000 還是 10080
    return amount
