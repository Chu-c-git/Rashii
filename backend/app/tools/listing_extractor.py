"""591 刊登頁擷取工具（入口 A）。

只擷取使用者貼上的單一頁面，不做批次爬取。

做法：591 詳情頁（rent.591.com.tw/<id>）是伺服器端渲染（SSR）的 HTML，
不需要 JS、cookie 或 token，一次 GET 即可取得：
  - JSON-LD（rent-detail-structured-data）：租金、坪數、照片網址、標題
  - 頁面文字：地址、租金含項目、仲介服務費說明、詳細欄位
照片網址在 JSON-LD 內，所以直接用 httpx 下載並轉成 data URL，不需要 headless browser。

解析（parse_591_html）是純函式，與網路存取（fetch_591_html / extract_591）分開，方便測試。
"""

import base64
import html as html_lib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import get_args

import httpx

from app.agents.state import Listing, RoomType
from app.tools.input_parsing import parse_fee_ntd

# 591 網址：rent.591.com.tw/<id>、rent-detail-<id>.html、手機版 m.591.com.tw/...<id>...
# 只接受租屋相關網域（rent / m / www / 無子網域），不含 sale.591 等買賣站
URL_PATTERN = re.compile(r"https?://(?:rent\.|m\.|www\.)?591\.com\.tw/", re.IGNORECASE)
_ID_PATTERNS = (
    re.compile(r"rent-detail-(\d+)", re.IGNORECASE),
    re.compile(r"mobile-detail-(?:\d+-)?(\d+)", re.IGNORECASE),
    re.compile(r"[?&](?:houseId|post_id|id)=(\d+)", re.IGNORECASE),
    re.compile(r"/(?:home/)?(?:rent/)?(?:detail/)?(\d{6,})(?:[/?#.]|$)"),
)

DETAIL_URL = "https://rent.591.com.tw/{id}"
USER_AGENT = "Mozilla/5.0 (compatible; RashiiBot/0.1; academic project)"
TIMEOUT_SEC = 10.0  # 單次請求逾時（秒）
MAX_PHOTOS = 8  # 最多下載的照片張數

# 租金含項目的正規化名稱（頁面寫「水費、網路」→ 水、網路）
_FEE_ALIASES = {"水費": "水", "電費": "電", "瓦斯費": "瓦斯", "網路費": "網路"}
_NO_SERVICE_FEE = ("不收服務費", "無需服務費", "免服務費", "免仲介費", "不收仲介費", "無服務費")
_HAS_SERVICE_FEE = re.compile(
    r"(?:收取?|需付|另付)[^。，,\n|]{0,6}(?:服務費|仲介費)|服務費\s*[:：]?\s*\d"
)
_MONEY = r"(\d{1,3}(?:,\d{3})+|\d{4,6})"


class ListingFetchError(Exception):
    """591 頁面取得或解析失敗（網路、HTTP 狀態、頁面格式改版、物件已下架）。"""


@dataclass
class ExtractedListing:
    listing: Listing
    photos: list[str] = field(default_factory=list)  # data URL；抓不到時為空
    conflicts: list[str] = field(default_factory=list)  # 刊登欄位彼此矛盾之處


@dataclass
class ParsedListing:
    """parse_591_html 的結果：Listing 欄位 + 尚未下載的照片網址 + 矛盾說明。"""

    listing: Listing
    photo_urls: list[str]
    conflicts: list[str]
    mgmt_fee_monthly: int | None = None  # 管理費（元/月）；0 = 無或已含在租金；None = 刊登未載明


def parse_591_id(url: str) -> str | None:
    """從 591 網址取出物件編號；不是 591 租屋網址回傳 None。"""
    url = url.strip()
    if not URL_PATTERN.match(url):
        return None
    for pattern in _ID_PATTERNS:
        match = pattern.search(url)
        if match:
            return match.group(1)
    return None


# ---------------------------------------------------------------- 解析（純函式）


def _visible_text(raw_html: str) -> str:
    """去掉 script/style 與標籤，以「|」分隔文字片段（保留欄位順序）。"""
    body = re.sub(r"<(script|style)\b.*?</\1>", "|", raw_html, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", "|", body)
    body = html_lib.unescape(body)
    return re.sub(r"\|[\s|]*", "|", body)


def _json_ld_property(raw_html: str) -> dict:
    """取出 JSON-LD 裡的房源節點（Accommodation）；找不到回傳空 dict。"""
    match = re.search(
        r'<script[^>]*id="rent-detail-structured-data"[^>]*>(.*?)</script>', raw_html, re.S
    )
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    for node in data.get("@graph", []):
        node_type = node.get("@type")
        types = node_type if isinstance(node_type, list) else [node_type]
        if "Accommodation" in types:
            return node
    return {}


def _to_int(text: str) -> int:
    return int(text.replace(",", ""))


def _field_after(text: str, label: str) -> str | None:
    """取出「label|value|」中的 value。"""
    match = re.search(rf"\|{re.escape(label)}\|([^|]+)\|", text)
    return match.group(1).strip() if match else None


def _parse_floor(segment: str) -> int | None:
    """「4F/5F」→ 4；「B1/5F」「B1F/5F」→ -1；頂樓加蓋、整棟等無法解析的回傳 None。"""
    match = re.fullmatch(r"(B)?(\d+)\s*F?\s*(?:/\s*\d+\s*F?)?", segment.strip(), re.I)
    if not match:
        return None
    number = int(match.group(2))
    if match.group(1):
        return -number if number > 0 else None
    return number if number > 0 else None


def _find_floor(text: str) -> int | None:
    """樓層取自資訊列（「N坪」後面那一格），不看描述裡的自由文字。"""
    for match in re.finditer(r"\|\s*\d+(?:\.\d+)?\s*坪\s*\|([^|]+)\|", text):
        floor = _parse_floor(match.group(1))
        if floor is not None:
            return floor
    return None


def _parse_age(text: str) -> float | None:
    """屋齡欄位「55年」→ 55.0；「-」「未提供」等回傳 None。"""
    match = re.match(r"(\d+(?:\.\d+)?)\s*年", _field_after(text, "屋齡") or "")
    return float(match.group(1)) if match else None


def _dedupe_photos(urls: list[str]) -> list[str]:
    """同一張照片常有多種尺寸版本（!1000x... 與 !fit.1000x...），以檔名去重並保留順序。"""
    seen: set[str] = set()
    result: list[str] = []
    for url in urls:
        key = url.split("!", 1)[0]
        if key not in seen:
            seen.add(key)
            result.append(url)
    return result


def _parse_fees(contain_text: str | None) -> list[str]:
    if not contain_text or contain_text.strip() in ("無", "-"):
        return []
    items = [p.strip() for p in re.split(r"[、,，/]", contain_text) if p.strip()]
    return [_FEE_ALIASES.get(item, item) for item in items]


def _parse_mgmt_fee(text: str) -> int | None:
    """管理費（元/月）：租金含管理費或寫「無」為 0，「N元/月」為 N，沒寫回傳 None。"""
    if "管理費" in re.split(r"[、,，/]", _field_after(text, "租金含") or ""):
        return 0  # 已含在租金裡，不另收
    raw = _field_after(text, "管理費")
    if raw is None or raw.startswith("仲介"):
        return None
    return parse_fee_ntd(raw)


def _parse_service_fee(text: str) -> bool | None:
    if any(phrase in text for phrase in _NO_SERVICE_FEE):
        return False
    if _HAS_SERVICE_FEE.search(text):
        return True
    return None


def _find_conflicts(
    *,
    price: int | None,
    area: float | None,
    title: str,
    description: str,
    detail_rent: int | None,
    detail_area: float | None,
) -> list[str]:
    """標題、描述、詳細欄位彼此矛盾時，回傳繁體中文說明。"""
    conflicts: list[str] = []
    if price is not None and detail_rent is not None and price != detail_rent:
        conflicts.append(
            f"租金不一致：結構化資料為 {price:,} 元/月，詳細欄位為 {detail_rent:,} 元/月"
        )
    title_rents = {_to_int(m) for m in re.findall(_MONEY + r"\s*元", title)}
    desc_rents = {_to_int(m) for m in re.findall(_MONEY + r"\s*元\s*/\s*月", description)}
    reference = price if price is not None else detail_rent
    if reference is not None:
        for source, values in (("標題", title_rents), ("描述", desc_rents)):
            for value in sorted(values - {reference}):
                conflicts.append(
                    f"租金不一致：{source}寫 {value:,} 元，刊登價格為 {reference:,} 元/月"
                )
    if area is not None and detail_area is not None and area != detail_area:
        conflicts.append(f"坪數不一致：結構化資料為 {area:g} 坪，詳細欄位為 {detail_area:g} 坪")
    reference_area = area if area is not None else detail_area
    if reference_area is not None:
        for match in re.findall(r"(\d+(?:\.\d+)?)\s*坪", title):
            if float(match) != reference_area:
                conflicts.append(f"坪數不一致：標題寫 {match} 坪，刊登坪數為 {reference_area:g} 坪")
    return conflicts


def parse_591_html(raw_html: str, source_id: str) -> ParsedListing:
    """解析 591 詳情頁 HTML。缺少租金與地址等核心資料時丟 ListingFetchError（多半是下架或改版）。"""
    prop = _json_ld_property(raw_html)
    text = _visible_text(raw_html)

    title_match = re.search(r"<title>(.*?)</title>", raw_html, re.S)
    title = (
        html_lib.unescape(title_match.group(1)).replace(" - 591租屋網", "").strip()
        if title_match
        else ""
    )

    price_raw = (prop.get("offers") or {}).get("price")
    price = int(price_raw) if isinstance(price_raw, int | float) and price_raw > 0 else None
    detail_rent_text = _field_after(text, "租金")
    detail_rent_match = re.match(_MONEY, detail_rent_text or "")
    detail_rent = _to_int(detail_rent_match.group(1)) if detail_rent_match else None
    rent = price if price is not None else detail_rent

    area_raw = (prop.get("floorSize") or {}).get("value")
    area = float(area_raw) if isinstance(area_raw, int | float) and area_raw > 0 else None
    detail_area_match = re.match(r"(\d+(?:\.\d+)?)\s*坪", _field_after(text, "可使用面積") or "")
    detail_area = float(detail_area_match.group(1)) if detail_area_match else None
    if area is None:
        area = detail_area

    address_match = re.search(r"址[:：]\|([^|]+)\|", text)
    address = address_match.group(1).strip() if address_match else None
    code_match = re.search(r"\|([^|]+[市縣])\|([^|]+[區鄉鎮市])\|([^|]+)\|(R\d+)\|", text)
    if address and code_match and not address.startswith(code_match.group(1)):
        address = code_match.group(1) + address  # 頁面地址常省略縣市，補上以利地理編碼
    page_code = code_match.group(4) if code_match else f"R{source_id}"

    # 房型是麵包屑裡 R 編號前一格；選單與描述也有同樣字眼，所以不搜整頁
    crumb_room = code_match.group(3).strip() if code_match else None
    room_type: RoomType | None = crumb_room if crumb_room in get_args(RoomType) else None  # type: ignore[assignment]

    if rent is None and address is None:
        raise ListingFetchError("找不到租金與地址，物件可能已下架或 591 頁面格式已改版")

    included = _parse_fees(_field_after(text, "租金含"))
    description = "|".join(re.findall(r"屋主說\|(.*?)\|房屋詳情", text, re.S)[:1])
    photo_urls = _dedupe_photos([u for u in prop.get("image", []) if isinstance(u, str)])

    listing = Listing(
        source="591",
        source_id=page_code,
        rent_ntd=rent,
        address=address,
        area_ping=area,
        floor=_find_floor(text),
        age_years=_parse_age(text),
        room_type=room_type,
        included_fees=included,
        service_fee=_parse_service_fee(text),
    )
    conflicts = _find_conflicts(
        price=price,
        area=float(area_raw) if area_raw else None,
        title=title,
        description=description,
        detail_rent=detail_rent,
        detail_area=detail_area,
    )
    return ParsedListing(
        listing=listing,
        photo_urls=photo_urls,
        conflicts=conflicts,
        mgmt_fee_monthly=_parse_mgmt_fee(text),
    )


# ---------------------------------------------------------------- 網路存取


def fetch_591_html(client: httpx.Client, source_id: str) -> str:
    """下載詳情頁 HTML；網路錯誤或非 200 一律轉成 ListingFetchError。"""
    try:
        response = client.get(DETAIL_URL.format(id=source_id))
    except httpx.HTTPError as exc:
        raise ListingFetchError(f"連線 591 失敗：{exc}") from exc
    if response.status_code != 200:
        raise ListingFetchError(f"591 回應 HTTP {response.status_code}，物件可能已下架")
    return response.text


def _download_photo(client: httpx.Client, url: str) -> str | None:
    """下載單張照片轉 data URL；失敗回傳 None（照片是加分項，不讓整個擷取失敗）。"""
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    mime = response.headers.get("content-type", "image/jpeg").split(";")[0].strip()
    if not mime.startswith("image/"):
        return None
    return f"data:{mime};base64,{base64.b64encode(response.content).decode()}"


def _new_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-TW,zh;q=0.9"},
        timeout=TIMEOUT_SEC,
        follow_redirects=True,
    )


def fetch_591_listing(
    url: str, *, client: httpx.Client | None = None, max_photos: int = MAX_PHOTOS
) -> ParsedListing:
    """取得並解析單一 591 刊登頁，只回傳照片網址、不下載照片（供 MCP 工具使用）。

    失敗丟 ListingFetchError。client 可注入（測試用 httpx.MockTransport）。
    """
    source_id = parse_591_id(url)
    if source_id is None:
        raise ListingFetchError("不是 591 租屋網址")
    http = client or _new_client()
    try:
        parsed = parse_591_html(fetch_591_html(http, source_id), source_id)
    finally:
        if client is None:
            http.close()
    parsed.photo_urls = parsed.photo_urls[:max_photos]
    return parsed


def download_photos(urls: list[str], *, client: httpx.Client | None = None) -> list[str]:
    """把照片網址下載成 data URL；個別照片失敗就略過，不丟例外。"""
    if not urls:
        return []
    http = client or _new_client()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            downloaded = list(pool.map(lambda u: _download_photo(http, u), urls))
    finally:
        if client is None:
            http.close()
    return [p for p in downloaded if p]


def extract_591(
    url: str, *, client: httpx.Client | None = None, max_photos: int = MAX_PHOTOS
) -> ExtractedListing:
    """擷取單一 591 刊登頁並下載照片；失敗丟 ListingFetchError，呼叫端應改請使用者上傳照片。

    由 fetch_591_listing + download_photos 組成。
    """
    http = client or _new_client()
    try:
        parsed = fetch_591_listing(url, client=http, max_photos=max_photos)
        photos = download_photos(parsed.photo_urls, client=http)
    finally:
        if client is None:
            http.close()
    return ExtractedListing(listing=parsed.listing, photos=photos, conflicts=parsed.conflicts)
