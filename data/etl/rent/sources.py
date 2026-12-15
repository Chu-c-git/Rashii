"""租金統計來源：591 歷史月快照與 591 即時爬蟲 → 標準化租屋紀錄。

輸出欄位（每個 loader / transform 回傳的 DataFrame 皆相同）：
- record_id: str            來源內唯一鍵
- source: str               'rental591_history' | 'rental591'
- map_source: str           stats.room_type_map.source 的鍵；兩個 591 來源皆為 'rental591'
- room_type_raw: str | None 來源原始房型文字（對應 room_type_map.source_value；缺值為 None）
- month: datetime.date      該月 1 日（Asia/Taipei）
- h3_r10: str | None        H3 解析度 10 cell
- rent_twd_per_month: float | None  租金（元/月），不含管理費、車位費
- area_ping: float | None   坪數（坪）

剔除/摘要計數：transform 會把計數放在 ``df.attrs["stats"]``（dict），loader 另外以 logging
（INFO）輸出。transform 為純函式（不做 I/O），loader 只負責讀取 Supabase 並呼叫 transform。
"""

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

import h3
import pandas as pd

logger = logging.getLogger(__name__)

TZ = "Asia/Taipei"
H3_RES = 10
MAP_SOURCE_591 = "rental591"
SOURCE_HISTORY = "rental591_history"
SOURCE_LIVE = "rental591"
ACTIVE_STATUS = "active"
NULL_KEY = "(null)"  # 計數字典中代表 NULL 的鍵

RECORD_COLUMNS = [
    "record_id",
    "source",
    "map_source",
    "room_type_raw",
    "month",
    "h3_r10",
    "rent_twd_per_month",
    "area_ping",
]

HISTORY_SCHEMA = "rental591_history"
HISTORY_VIEW = "listing_month_v"
HISTORY_SELECT = (
    "listing_key,period,listing_type,listing_type_label,rent_monthly,area_ping,"
    "h3_r10,coord_flag,quality_flag,rent_status"
)
LIVE_SCHEMA = "rental591"
LIVE_LISTING_SELECT = "listing_id,kind,lat,lng,area_ping,first_seen_at,last_seen_at,delisted_at"
LIVE_SNAPSHOT_SELECT = "snapshot_id,listing_id,price_twd_per_month,status,crawled_at"


# ---------------------------------------------------------------------------
# 共用小工具（純函式）
# ---------------------------------------------------------------------------
def _is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA or v is pd.NaT


def _to_float(v: Any) -> float | None:
    return None if _is_missing(v) else float(v)


def _to_text(v: Any) -> str | None:
    if _is_missing(v):
        return None
    s = str(v).strip()
    return s or None


def _key(v: Any) -> str:
    """計數用鍵：NULL → '(null)'。"""
    t = _to_text(v)
    return NULL_KEY if t is None else t


FLOAT_COLUMNS = ["rent_twd_per_month", "area_ping"]


def _finalize(records: list[dict], stats: dict) -> pd.DataFrame:
    """組成輸出 DataFrame。文字/日期欄固定為 object dtype，缺值保留為 None
    （pandas 3 預設 str dtype 會把 None 轉成 NaN）。"""
    data = {
        c: pd.Series([r[c] for r in records], dtype="float64" if c in FLOAT_COLUMNS else "object")
        for c in RECORD_COLUMNS
    }
    df = pd.DataFrame(data, columns=RECORD_COLUMNS)
    df.attrs["stats"] = stats
    return df


def to_taipei(ts: Any) -> pd.Timestamp | None:
    """時間戳轉 Asia/Taipei；無時區的值視為 UTC（Supabase timestamptz 一律帶時區）。"""
    if _is_missing(ts):
        return None
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    return t.tz_convert(TZ)


def month_start(ts: Any) -> date | None:
    """時間戳所在月份（Asia/Taipei）的 1 日。"""
    t = to_taipei(ts)
    return None if t is None else date(t.year, t.month, 1)


def next_month(m: date) -> date:
    return date(m.year + 1, 1, 1) if m.month == 12 else date(m.year, m.month + 1, 1)


def month_range(start: date, end: date) -> list[date]:
    """start..end（含）之間每月 1 日；end 早於 start 時只回傳 start。"""
    months = [start]
    while months[-1] < end:
        months.append(next_month(months[-1]))
    return months


def month_end_exclusive(m: date) -> pd.Timestamp:
    """月份 m 結束時刻（= 下月 1 日 00:00 Asia/Taipei，不含）。"""
    return pd.Timestamp(next_month(m)).tz_localize(TZ)


# ---------------------------------------------------------------------------
# 來源 1：rental591_history.listing_month_v
# ---------------------------------------------------------------------------
def history_to_records(rows: Iterable[Mapping] | pd.DataFrame) -> pd.DataFrame:
    """歷史月快照 → 標準化紀錄。

    - 保留所有 rent_status / quality_flag（不過濾）
    - 剔除 h3_r10 為 NULL 的列，依 coord_flag 計數
    stats：input_rows、output_rows、dropped_null_h3_by_coord_flag、
           quality_flag_by_month（輸出列，{月份 ISO: {quality_flag: 筆數}}）、
           rent_status_counts（輸出列）
    """
    if isinstance(rows, pd.DataFrame):
        rows = rows.to_dict("records")
    records: list[dict] = []
    dropped: Counter[str] = Counter()
    qf_by_month: dict[str, Counter[str]] = {}
    status_counts: Counter[str] = Counter()
    n_in = 0
    for r in rows:
        n_in += 1
        h3_cell = _to_text(r.get("h3_r10"))
        if h3_cell is None:
            dropped[_key(r.get("coord_flag"))] += 1
            continue
        p = pd.Timestamp(r["period"])
        m = date(p.year, p.month, 1)
        records.append(
            {
                "record_id": f"{r['listing_key']}|{m.isoformat()}",
                "source": SOURCE_HISTORY,
                "map_source": MAP_SOURCE_591,
                "room_type_raw": _to_text(r.get("listing_type_label")),
                "month": m,
                "h3_r10": h3_cell,
                "rent_twd_per_month": _to_float(r.get("rent_monthly")),
                "area_ping": _to_float(r.get("area_ping")),
            }
        )
        qf_by_month.setdefault(m.isoformat(), Counter())[_key(r.get("quality_flag"))] += 1
        status_counts[_key(r.get("rent_status"))] += 1
    stats = {
        "source": SOURCE_HISTORY,
        "input_rows": n_in,
        "output_rows": len(records),
        "dropped_null_h3_by_coord_flag": dict(dropped),
        "quality_flag_by_month": {k: dict(v) for k, v in sorted(qf_by_month.items())},
        "rent_status_counts": dict(status_counts),
    }
    return _finalize(records, stats)


def load_rental591_history(client: Any, cache_path: str | Path | None = None) -> pd.DataFrame:
    """讀取 listing_month_v（分頁，依主鍵排序）並轉成標準化紀錄。

    cache_path：若給定且檔案存在則直接讀取 parquet；否則下載後寫入（data/raw/ 不進版控）。
    """
    p = Path(cache_path) if cache_path else None
    raw: pd.DataFrame | None = None
    if p is not None and p.exists():
        raw = pd.read_parquet(p)
        logger.info("讀取快取 %s（%d 列）", p, len(raw))
    if raw is None:
        raw = pd.DataFrame(
            list(
                client.select(
                    HISTORY_SCHEMA, HISTORY_VIEW, HISTORY_SELECT, order="listing_key,period"
                )
            )
        )
        if p is not None:
            p.parent.mkdir(parents=True, exist_ok=True)
            raw.to_parquet(p, index=False)
    df = history_to_records(raw)
    logger.info("%s stats: %s", SOURCE_HISTORY, df.attrs["stats"])
    return df


# ---------------------------------------------------------------------------
# 來源 2：rental591.listings + listing_snapshots（即時爬蟲）
# ---------------------------------------------------------------------------
def price_as_of(snapshots: list[Mapping], cutoff: pd.Timestamp) -> Mapping | None:
    """cutoff（不含）之前最新的一筆 snapshot；都沒有則回傳最早一筆。

    snapshots 需已依 crawled_at 由舊到新排序，且 crawled_at 已轉為 Timestamp。
    """
    if not snapshots:
        return None
    chosen = None
    for s in snapshots:
        if s["crawled_at"] < cutoff:
            chosen = s
        else:
            break
    return chosen if chosen is not None else snapshots[0]


def live_to_records(
    listings: Iterable[Mapping] | pd.DataFrame,
    snapshots: Iterable[Mapping] | pd.DataFrame,
) -> pd.DataFrame:
    """即時爬蟲 listings + snapshots → 每物件 × 月份 的標準化紀錄。

    - 月份：first_seen_at 所在月 ~ (delisted_at 若非 NULL，否則 last_seen_at) 所在月（Asia/Taipei）
    - 該月價格：crawled_at <= 月底 的最新 snapshot；若無則取最早一筆
    - 該 snapshot 的 status 非 'active' 的月份剔除
    - h3_r10 由 lat/lng 計算，缺座標時為 None（保留並計數）
    stats：input_listings、output_rows、dropped_listing_no_first_seen、
           dropped_listing_no_snapshot、dropped_month_non_active_by_status、
           missing_coords_listings、missing_coords_rows
    """
    if isinstance(listings, pd.DataFrame):
        listings = listings.to_dict("records")
    if isinstance(snapshots, pd.DataFrame):
        snapshots = snapshots.to_dict("records")

    snaps_by_listing: dict[Any, list[dict]] = {}
    for s in snapshots:
        crawled = to_taipei(s.get("crawled_at"))
        if crawled is None:
            continue
        snaps_by_listing.setdefault(s["listing_id"], []).append({**s, "crawled_at": crawled})
    for lst in snaps_by_listing.values():
        lst.sort(key=lambda s: (s["crawled_at"], s.get("snapshot_id") or 0))

    records: list[dict] = []
    n_in = 0
    no_first_seen = 0
    no_snapshot = 0
    missing_coords_listings = 0
    missing_coords_rows = 0
    non_active: Counter[str] = Counter()
    for li in listings:
        n_in += 1
        lid = li["listing_id"]
        start = month_start(li.get("first_seen_at"))
        if start is None:
            no_first_seen += 1
            continue
        snaps = snaps_by_listing.get(lid, [])
        if not snaps:
            no_snapshot += 1
            continue
        end_ts = li.get("delisted_at")
        if _is_missing(end_ts):
            end_ts = li.get("last_seen_at")
        end = month_start(end_ts) or start

        lat, lng = _to_float(li.get("lat")), _to_float(li.get("lng"))
        has_coords = lat is not None and lng is not None and not (lat == 0.0 and lng == 0.0)
        h3_cell = h3.latlng_to_cell(lat, lng, H3_RES) if has_coords else None
        if h3_cell is None:
            missing_coords_listings += 1

        for m in month_range(start, end):
            snap = price_as_of(snaps, month_end_exclusive(m))
            status = _key(snap.get("status"))
            if status != ACTIVE_STATUS:
                non_active[status] += 1
                continue
            if h3_cell is None:
                missing_coords_rows += 1
            records.append(
                {
                    "record_id": f"{lid}|{m.isoformat()}",
                    "source": SOURCE_LIVE,
                    "map_source": MAP_SOURCE_591,
                    "room_type_raw": _to_text(li.get("kind")),
                    "month": m,
                    "h3_r10": h3_cell,
                    "rent_twd_per_month": _to_float(snap.get("price_twd_per_month")),
                    "area_ping": _to_float(li.get("area_ping")),
                }
            )
    stats = {
        "source": SOURCE_LIVE,
        "input_listings": n_in,
        "output_rows": len(records),
        "dropped_listing_no_first_seen": no_first_seen,
        "dropped_listing_no_snapshot": no_snapshot,
        "dropped_month_non_active_by_status": dict(non_active),
        "missing_coords_listings": missing_coords_listings,
        "missing_coords_rows": missing_coords_rows,
    }
    return _finalize(records, stats)


def load_rental591_live(client: Any) -> pd.DataFrame:
    """讀取 rental591.listings 與 listing_snapshots（依主鍵分頁）並轉成標準化紀錄。"""
    listings = list(client.select(LIVE_SCHEMA, "listings", LIVE_LISTING_SELECT, order="listing_id"))
    snapshots = list(
        client.select(LIVE_SCHEMA, "listing_snapshots", LIVE_SNAPSHOT_SELECT, order="snapshot_id")
    )
    df = live_to_records(listings, snapshots)
    logger.info("%s stats: %s", SOURCE_LIVE, df.attrs["stats"])
    return df
