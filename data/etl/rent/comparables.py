"""比較案例的純函式：各來源原始列 → stats.rent_comparables 的標準化紀錄（不做 I/O）。

房型對照與租金、坪數驗證沿用 etl/rent/aggregate.py，與月統計的規則一致。
三個來源各有一個 *_to_comparables，回傳相同欄位。
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

import h3
import pandas as pd

from etl.rent import aggregate
from etl.rent.sources import H3_RES, MAP_SOURCE_591, SOURCE_HISTORY, SOURCE_LIVE, to_taipei

SOURCE_LVR = "lvr"
PRECISION_LISTING = "listing"  # 刊登頁提供的座標
PRECISION_ADDRESS = "address"  # 由門牌地址定位（TGOS）

PING_PER_M2 = 0.3025  # 1 平方公尺 = 0.3025 坪
DAYS_PER_YEAR = 365.25

# 各來源建物型態 → 591 爬蟲的用語；不在表內的值原樣保留
BUILDING_TYPE_MAP = {
    "公寓(5樓含以下無電梯)": "公寓",
    "華廈(10層含以下有電梯)": "電梯大樓",
    "住宅大樓(11層含以上有電梯)": "電梯大樓",
    "透天": "透天厝",
}
SPECIAL_RELATION_NOTE = "特殊關係間之租賃"  # 內政部備註的固定用語
MASTER_LEASE_SERVICE = "一般包租"  # 房東租給包租業者，不是房客付的租金
SOCIAL_HOUSING_PREFIX = "社會住宅"

# 寫入資料表的欄位（computed_at 由 aggregate.to_json_rows 補上）
TABLE_COLUMNS = [
    "source",
    "source_id",
    "h3_r10",
    "lat",
    "lng",
    "geocode_precision",
    "address",
    "room_type",
    "rent_twd_per_month",
    "area_ping",
    "floor",
    "total_floors",
    "building_type",
    "building_age_years",
    "event_date",
    "is_social_housing",
]
# 對照房型前的紀錄欄位：room_type 尚未產生，多了對照用的兩欄
RECORD_COLUMNS = [c for c in TABLE_COLUMNS if c != "room_type"] + ["map_source", "room_type_raw"]


def listings_to_comparables(listings: Iterable[Mapping[str, Any]]) -> pd.DataFrame:
    """rental591.listings → 每個物件一筆紀錄，租金取最新刊登價。

    - source_id 用 post_id（591 網址上的編號），不是資料庫流水號 listing_id
    - event_date 取 last_seen_at（台北日期）：代表這個價格最後一次確認仍在刊登的日期
    - 缺座標者 h3_r10 為 None，由 aggregate.validate_records 排除並計數
    """
    records = []
    for li in listings:
        lat, lng = li["lat"], li["lng"]
        has_coords = (
            lat is not None
            and lng is not None
            and not (float(lat) == 0.0 and float(lng) == 0.0)
        )
        records.append(
            {
                "source": SOURCE_LIVE,
                "source_id": str(li["post_id"]),
                "h3_r10": h3.latlng_to_cell(lat, lng, H3_RES) if has_coords else None,
                "lat": lat,
                "lng": lng,
                "geocode_precision": PRECISION_LISTING,
                "address": li["address"] or None,
                "rent_twd_per_month": li["latest_price_twd_per_month"],
                "area_ping": li["area_ping"],
                "floor": li["floor"],
                "total_floors": li["total_floors"],
                "building_type": li["building_type"] or None,
                "building_age_years": li["building_age_years"],
                "event_date": to_taipei(li["last_seen_at"]).date(),
                "is_social_housing": False,
                "map_source": MAP_SOURCE_591,
                "room_type_raw": li["kind"] or None,
            }
        )
    return _to_frame(records)


def history_to_comparables(
    rows: Iterable[Mapping[str, Any]], live_ids: set[str]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """rental591_history.listing_month_v → 每個物件一筆（取最新月份），回傳 (紀錄, 排除筆數)。

    - 同一物件會出現在多個月份，只留最新一筆，避免重複計算
    - 爬蟲已有的物件（live_ids）以爬蟲為準；重新刊登會換編號，所以首尾兩個編號都比對
    - event_date 只精確到月（快照月份 1 日）
    """
    latest: dict[str, Mapping[str, Any]] = {}
    drops = {"older_month": 0, "in_live_crawl": 0}
    for row in rows:
        key = str(row["listing_key"])
        if key in live_ids or str(row["max_listing_id"]) in live_ids:
            drops["in_live_crawl"] += 1
            continue
        if key in latest:
            drops["older_month"] += 1
            if row["period"] <= latest[key]["period"]:
                continue
        latest[key] = row

    records = [
        {
            "source": SOURCE_HISTORY,
            "source_id": key,
            "h3_r10": row["h3_r10"],
            "lat": row["lat"],
            "lng": row["lng"],
            "geocode_precision": PRECISION_LISTING,
            "address": None,
            "rent_twd_per_month": row["rent_monthly"],
            "area_ping": row["area_ping"],
            "floor": row["floor"] or None,
            "total_floors": row["total_floors"] or None,
            "building_type": _building_type(row["building_type_label"]),
            "building_age_years": None,
            "event_date": date.fromisoformat(row["period"]),
            "is_social_housing": False,
            "map_source": MAP_SOURCE_591,
            "room_type_raw": row["listing_type_label"],
        }
        for key, row in latest.items()
    ]
    return _to_frame(records), drops


def lvr_to_comparables(
    rentals: Iterable[Mapping[str, Any]], addresses: Iterable[Mapping[str, Any]]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """lvr.rental（住宅）+ lvr.address → 每筆成交一筆紀錄，回傳 (紀錄, 排除筆數)。

    不能代表單一住宅市價的案件先排除，每筆只計入第一個符合的原因：
    - with_parking：含車位（多數未拆分車位租金，總額會偏高）
    - multiple_buildings：一次租多個建物
    - special_relation：親友、員工等特殊關係
    - master_lease：房東租給包租業者
    社會住宅案件保留，但標記 is_social_housing。
    """
    address_by_id = {a["addr_id"]: a for a in addresses}
    drops: Counter[str] = Counter(
        with_parking=0, multiple_buildings=0, special_relation=0, master_lease=0
    )
    records = []
    for r in rentals:
        service = r["rental_service"] or ""
        if r["parking_count"] > 0:
            drops["with_parking"] += 1
            continue
        if r["building_count"] > 1:
            drops["multiple_buildings"] += 1
            continue
        if SPECIAL_RELATION_NOTE in (r["note"] or ""):
            drops["special_relation"] += 1
            continue
        if service == MASTER_LEASE_SERVICE:
            drops["master_lease"] += 1
            continue
        addr = address_by_id.get(r["addr_id"], {})
        rent_date = date.fromisoformat(r["rent_date"])
        records.append(
            {
                "source": SOURCE_LVR,
                "source_id": r["serial_no"],
                "h3_r10": addr.get("h3_r10"),
                "lat": addr.get("lat"),
                "lng": addr.get("lng"),
                "geocode_precision": PRECISION_ADDRESS,
                "address": addr.get("address_norm"),
                "rent_twd_per_month": r["rent_total_ntd"],
                "area_ping": round(float(r["building_area_m2"]) * PING_PER_M2, 2),
                "floor": parse_floor(r["floor_raw"]),
                "total_floors": r["total_floors"],
                "building_type": _building_type(r["building_type"]),
                "building_age_years": _age_years(r["build_complete_date"], rent_date),
                "event_date": rent_date,
                "is_social_housing": service.startswith(SOCIAL_HOUSING_PREFIX),
                "map_source": SOURCE_LVR,
                "room_type_raw": r["rental_type"],
            }
        )
    return _to_frame(records), dict(drops)


def parse_floor(raw: str | None) -> int | None:
    """實價登錄樓層文字 → 整數，例如「十二層」→ 12、「地下一層」→ -1。

    整棟、多樓層或無法辨識者回傳 None。
    """
    if raw == "地下層":
        return -1
    m = re.fullmatch(r"(地下)?([一二三四五六七八九]?)(十?)([一二三四五六七八九]?)層", raw or "")
    if not m or not (m[2] or m[3]) or (m[2] and m[4] and not m[3]):
        return None
    digits = "零一二三四五六七八九"
    tens = (digits.index(m[2]) if m[2] else 1) * 10 if m[3] else 0
    ones = digits.index(m[4]) if m[4] else 0
    value = tens + ones if m[3] else digits.index(m[2])
    return -value if m[1] else value


def _building_type(raw: str | None) -> str | None:
    return BUILDING_TYPE_MAP.get(raw, raw) if raw else None


def _age_years(completed: str | None, at: date) -> float | None:
    """租賃當時的屋齡（年）。"""
    if not completed:
        return None
    return round((at - date.fromisoformat(completed)).days / DAYS_PER_YEAR, 1)


def _to_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    """object dtype：避免含空值的樓層被轉成浮點數（整數欄位會拒收 3.0）。"""
    return pd.DataFrame(records, columns=RECORD_COLUMNS, dtype="object")


def build_comparables(
    records: pd.DataFrame, map_rows: Iterable[Mapping[str, Any]]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """套用房型對照與資料驗證，回傳 (可寫入的紀錄, 各原因排除筆數)。"""
    mapped, room_drops = aggregate.apply_room_type_map(records, map_rows)
    valid, valid_drops = aggregate.validate_records(mapped)
    return valid[TABLE_COLUMNS], {**room_drops, **valid_drops}
