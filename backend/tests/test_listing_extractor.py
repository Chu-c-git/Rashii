import base64
import os
from pathlib import Path

import httpx
import pytest

from app.tools.listing_extractor import (
    ListingFetchError,
    _parse_mgmt_fee,
    download_photos,
    extract_591,
    fetch_591_listing,
    parse_591_html,
    parse_591_id,
)

FIXTURE = Path(__file__).parent / "fixtures" / "591_detail_22413225.html"
JPEG = b"\xff\xd8\xff\xe0fakejpeg"


def load_html() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def make_client(page: str | None = None, status: int = 200, photo_status: int = 200):
    """用 MockTransport 模擬 591：詳情頁回傳 page，照片網址回傳假 JPEG。"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "rent.591.com.tw":
            return httpx.Response(status, text=page if page is not None else load_html())
        return httpx.Response(photo_status, content=JPEG, headers={"content-type": "image/jpeg"})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


@pytest.mark.parametrize(
    "url",
    [
        "https://rent.591.com.tw/22413225",
        "https://rent.591.com.tw/22413225?kind=1",
        "https://rent.591.com.tw/rent-detail-22413225.html",
        "http://rent.591.com.tw/rent-detail-22413225.html#top",
        "https://m.591.com.tw/mobile-detail-22413225.html",
        "https://m.591.com.tw/mobile-detail-1-22413225.html",
        "https://m.591.com.tw/home/rent/detail?houseId=22413225",
        "  https://rent.591.com.tw/22413225  ",
    ],
)
def test_parse_591_id_variants(url):
    assert parse_591_id(url) == "22413225"


@pytest.mark.parametrize(
    "url", ["https://example.com/22413225", "https://sale.591.com.tw/22413225", "not a url"]
)
def test_parse_591_id_rejects_non_rent_urls(url):
    assert parse_591_id(url) is None


def test_parse_happy_path():
    parsed = parse_591_html(load_html(), "22413225")
    listing = parsed.listing
    assert listing.source == "591"
    assert listing.source_id == "R22413225"
    assert listing.rent_ntd == 20000  # 不應被 script 內的 99,999 干擾
    assert listing.address == "台北市內湖區麗山街46巷"
    assert listing.area_ping == 6.0
    assert listing.included_fees == ["水", "網路", "瓦斯"]
    assert listing.service_fee is False
    assert parsed.conflicts == []
    assert len(parsed.photo_urls) == 2  # 不同尺寸的同一張照片只留一次


def test_extract_downloads_photos_as_data_urls():
    client, seen = make_client()
    result = extract_591("https://rent.591.com.tw/22413225", client=client)
    assert result.listing.rent_ntd == 20000
    assert len(result.photos) == 2
    prefix = "data:image/jpeg;base64,"
    assert all(p.startswith(prefix) for p in result.photos)
    assert base64.b64decode(result.photos[0][len(prefix) :]) == JPEG
    assert seen[0] == "https://rent.591.com.tw/22413225"  # 舊式網址會被正規化


def test_fetch_listing_does_not_download_photos():
    client, seen = make_client()
    parsed = fetch_591_listing("https://rent.591.com.tw/22413225", client=client)
    assert parsed.listing.rent_ntd == 20000
    assert len(parsed.photo_urls) == 2
    assert seen == ["https://rent.591.com.tw/22413225"]  # 只有詳情頁，沒有照片請求


def test_download_photos_skips_failures():
    client, _ = make_client(photo_status=404)
    assert download_photos(["https://img.591.com.tw/a.jpg"], client=client) == []
    assert download_photos([], client=client) == []


def test_extract_accepts_rent_detail_url():
    client, seen = make_client()
    extract_591("https://rent.591.com.tw/rent-detail-22413225.html", client=client)
    assert seen[0] == "https://rent.591.com.tw/22413225"


def test_extract_respects_max_photos():
    client, _ = make_client()
    assert (
        len(extract_591("https://rent.591.com.tw/22413225", client=client, max_photos=1).photos)
        == 1
    )


def test_conflict_between_title_price_and_detail():
    page = load_html()
    page = page.replace("｜可租補 - 591租屋網", "｜19,000元｜可租補 - 591租屋網")
    page = page.replace("20,000元/月 (可申請租金補貼)", "21,000元/月 (可申請租金補貼)")
    page = page.replace(
        '<span>6坪</span></span></div>\n<div class="item"><span class="label">租金<',
        '<span>7坪</span></span></div>\n<div class="item"><span class="label">租金<',
    )
    conflicts = parse_591_html(page, "22413225").conflicts
    assert any("標題寫 19,000" in c for c in conflicts)
    assert any("詳細欄位為 21,000" in c for c in conflicts)
    assert any("詳細欄位為 7 坪" in c for c in conflicts)


def test_conflict_in_description_rent():
    page = load_html().replace("免仲介費，不計水", "每月 18,000 元/月 免仲介費，不計水")
    conflicts = parse_591_html(page, "22413225").conflicts
    assert any("描述寫 18,000" in c for c in conflicts)


def test_service_fee_unknown_and_charged():
    page = load_html().replace("無需服務費", "").replace("免仲介費", "")
    assert parse_591_html(page, "1").listing.service_fee is None
    charged = page.replace("屋主本人發佈，減少中間人干預，", "仲介收取服務費半個月租金")
    assert parse_591_html(charged, "1").listing.service_fee is True


def test_missing_photos_returns_empty_list():
    page = load_html()
    start = page.index('"image":[')
    end = page.index("]", start) + 1
    page = page[:start] + '"image":[]' + page[end:]
    client, _ = make_client(page)
    result = extract_591("https://rent.591.com.tw/22413225", client=client)
    assert result.photos == []
    assert result.listing.rent_ntd == 20000


def test_photo_download_failure_is_not_fatal():
    client, _ = make_client(photo_status=403)
    result = extract_591("https://rent.591.com.tw/22413225", client=client)
    assert result.photos == []
    assert result.listing.address is not None


def test_http_error_raises_listing_fetch_error():
    client, _ = make_client(page="not found", status=404)
    with pytest.raises(ListingFetchError, match="404"):
        extract_591("https://rent.591.com.tw/22413225", client=client)


def test_network_error_raises_listing_fetch_error():
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    client = httpx.Client(transport=httpx.MockTransport(boom))
    with pytest.raises(ListingFetchError):
        extract_591("https://rent.591.com.tw/22413225", client=client)


def test_unparseable_page_raises_listing_fetch_error():
    client, _ = make_client(page="<html><body>redirected to list</body></html>")
    with pytest.raises(ListingFetchError):
        extract_591("https://rent.591.com.tw/22413225", client=client)


def test_non_591_url_raises():
    with pytest.raises(ListingFetchError):
        extract_591("https://example.com/1")


@pytest.mark.skipif(os.getenv("RASHII_LIVE_591") != "1", reason="設 RASHII_LIVE_591=1 才連線 591")
def test_live_591_smoke():
    """連線冒煙測試：用目前列表第一筆物件，確認頁面結構未改版。"""
    import re

    with httpx.Client(
        headers={"User-Agent": "Mozilla/5.0 (compatible; RashiiBot/0.1; academic project)"},
        timeout=10,
        follow_redirects=True,
    ) as client:
        listing_page = client.get("https://rent.591.com.tw/list?region=1").text
        match = re.search(r"https://rent\.591\.com\.tw/(\d{7,})", listing_page)
        assert match, "列表頁找不到物件連結"
        result = extract_591(match.group(0), client=client)
    assert result.listing.rent_ntd and result.listing.rent_ntd > 0
    assert result.listing.address


def _with_age(html: str, age: str) -> str:
    return html.replace(
        "</body>", f"<div><span>屋齡</span><span>{age}</span><span>建物坪數</span></div></body>"
    )


def test_parse_floor_age_room_type_from_fixture():
    listing = parse_591_html(load_html(), "22413225").listing
    assert listing.floor == 4
    assert listing.room_type == "分租套房"
    assert listing.age_years is None  # 固定樣本沒有屋齡欄位


@pytest.mark.parametrize(
    ("floor_text", "expected"),
    [
        ("4F/5F ", 4),
        ("12F/15F", 12),
        ("1F/1F", 1),
        ("B1/5F", -1),
        ("B1F/5F", -1),
        ("B2/5F", -2),
        ("頂樓加蓋", None),
        ("整棟", None),
        ("", None),
    ],
)
def test_parse_floor_variants(floor_text, expected):
    page = load_html().replace("4F/5F", floor_text)
    assert parse_591_html(page, "22413225").listing.floor == expected


def test_floor_ignores_free_text_in_description():
    page = (
        load_html()
        .replace("</body>", "<p>屋主說|位於 9F/10F 的房間</p></body>")
        .replace("4F/5F", "頂樓加蓋")
    )
    assert parse_591_html(page, "22413225").listing.floor is None


@pytest.mark.parametrize(
    ("age_text", "expected"),
    [("55年", 55.0), ("3.5年", 3.5), ("-", None), ("未提供", None), ("", None)],
)
def test_parse_age_variants(age_text, expected):
    page = _with_age(load_html(), age_text)
    assert parse_591_html(page, "22413225").listing.age_years == expected


@pytest.mark.parametrize(
    ("room", "expected"),
    [
        ("整層住家", "整層住家"),
        ("獨立套房", "獨立套房"),
        ("雅房", "雅房"),
        ("車位", None),
        ("其他", None),
    ],
)
def test_parse_room_type_from_breadcrumb(room, expected):
    page = load_html().replace("<a>分租套房</a>", f"<a>{room}</a>")
    assert parse_591_html(page, "22413225").listing.room_type == expected


def test_room_type_not_taken_from_elsewhere_on_page():
    page = (
        load_html()
        .replace("<a>分租套房</a>", "<a>車位</a>")
        .replace("</body>", "<nav>整層住家|獨立套房</nav></body>")
    )
    assert parse_591_html(page, "22413225").listing.room_type is None


@pytest.mark.parametrize(
    ("fragment", "expected"),
    [
        ("|管理費|無|仲介: 黃小姐|", 0),
        ("|管理費|2,477元/月|仲介: 黃小姐|", 2477),
        ("|租金含|管理費|仲介: 高先生|", 0),
        ("|租金含|水費、管理費|仲介: 高先生|", 0),
        ("|管理費|511元/月|租金含|水費、網路|", 511),
        ("|租金含|水費、網路|另有額外費用300元|", None),
        ("|管理費|仲介: 高先生|", None),
        ("", None),
    ],
)
def test_parse_mgmt_fee_variants(fragment, expected):
    assert _parse_mgmt_fee(fragment) == expected


def test_mgmt_fee_from_fixture_is_zero():
    assert parse_591_html(load_html(), "22413225").mgmt_fee_monthly == 0  # 固定樣本：管理費 無
