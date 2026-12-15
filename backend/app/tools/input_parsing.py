"""使用者輸入的解析（純函式）：把各種寫法的金額轉成整數；看不懂就回 None，不猜。"""

import re
import unicodedata
from decimal import Decimal

# 18000／18,000／1.8萬，前後可帶 NT$、元、元/月
_RENT_PATTERN = re.compile(
    r"(?:NT)?\$?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(萬)?(?:元)?(?:/月)?", re.IGNORECASE
)


def parse_rent_ntd(value: object) -> int | None:
    """把開價轉成正整數（元/月）；空值、0、負數、非整數或無法解析時回傳 None。"""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    # NFKC：全形數字、逗號、＄ 轉半形
    text = re.sub(r"\s", "", unicodedata.normalize("NFKC", str(value)))
    match = _RENT_PATTERN.fullmatch(text)
    if match is None:
        return None
    # 用 Decimal 避免 1.13 × 10000 的浮點誤差
    amount = Decimal(match.group(1).replace(",", "")) * (10000 if match.group(2) else 1)
    return int(amount) if amount > 0 and amount == int(amount) else None
