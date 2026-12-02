"""591 刊登頁擷取工具（入口 A）。

只擷取使用者貼上的單一頁面，不做批次爬取。

TODO：實作 extract_591
  - 文字欄位（租金、坪數、樓層、地址、費用包含項目、是否收服務費）可用 HTTP 取得
  - 照片是 JS 載入，需群組決定：用 headless browser 抓，或請使用者自行上傳
  - 標題、描述、詳細欄位彼此矛盾時（例如租金 19,000 vs 20,000），列進 conflicts
"""

import re
from dataclasses import dataclass, field

from app.agents.state import Listing

URL_PATTERN = re.compile(r"https?://(?:rent\.)?591\.com\.tw/(?:rent-detail-)?(\d+)")


@dataclass
class ExtractedListing:
    listing: Listing
    photos: list[str] = field(default_factory=list)  # data URL；抓不到時為空
    conflicts: list[str] = field(default_factory=list)  # 刊登欄位彼此矛盾之處


def parse_591_id(url: str) -> str | None:
    """從 591 網址取出物件編號；不是 591 網址回傳 None。"""
    match = URL_PATTERN.match(url.strip())
    return match.group(1) if match else None


def extract_591(url: str) -> ExtractedListing:
    """擷取 591 刊登頁。尚未實作，呼叫端需捕捉 NotImplementedError 並改請使用者上傳照片。"""
    raise NotImplementedError("591 網址擷取尚未實作")
