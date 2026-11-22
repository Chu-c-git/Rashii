"""租金月統計的純函式：房型對照、資料驗證、h3 → 村里連結、分組彙總。

輸入為 etl/rent/sources.py 產生的標準化紀錄（DataFrame），欄位：
record_id、source、map_source、room_type_raw、month（該月 1 日的 datetime.date）、
h3_r10、rent_twd_per_month（元/月）、area_ping（坪）。

所有函式不做 I/O，排除筆數一律回傳精確計數，不做任何近似；
金額只在最後輸出時四捨五入到小數 1 位。
"""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

import pandas as pd

# 有效租金範圍（元/月，含端點）；範圍外視為異常值排除
MIN_RENT_TWD_PER_MONTH = 1_000
MAX_RENT_TWD_PER_MONTH = 500_000

# 有效坪數範圍（坪，含端點）；範圍外只把坪數設為空值，不排除該筆
MIN_AREA_PING = 1
MAX_AREA_PING = 500

# 來源房型為 NULL 時，在 stats.room_type_map 以此字串表示
NULL_SOURCE_VALUE = "(null)"

# 新出現的來源房型值寫入對照表時的備註
NEW_VALUE_NOTE = "新出現值，待確認"

# 金額輸出小數位數
MONEY_DECIMALS = 1

STAT_COLUMNS = [
    "n",
    "mean_rent_twd_per_month",
    "median_rent_twd_per_month",
    "n_with_area",
    "mean_rent_twd_per_ping",
    "median_rent_twd_per_ping",
]


# ---------------------------------------------------------------------------
# 1. 房型對照
# ---------------------------------------------------------------------------
def _source_value(raw: Any) -> str:
    """來源房型原始值 → 對照表的 source_value（NULL/NaN 轉成 '(null)'）。"""
    if raw is None or (not isinstance(raw, str) and pd.isna(raw)):
        return NULL_SOURCE_VALUE
    return str(raw)


def _map_keys(records: pd.DataFrame) -> pd.Series:
    """每筆紀錄的對照鍵 (map_source, source_value)。"""
    values = records["room_type_raw"].map(_source_value)
    return pd.Series(list(zip(records["map_source"], values, strict=True)), index=records.index)


def _map_lookup(map_rows: Iterable[Mapping[str, Any]]) -> dict[tuple[str, str], str | None]:
    """對照表列 → {(source, source_value): room_type 或 None}。"""
    lookup: dict[tuple[str, str], str | None] = {}
    for row in map_rows:
        room_type = row.get("room_type")
        if room_type is not None and not isinstance(room_type, str) and pd.isna(room_type):
            room_type = None
        lookup[(row["source"], row["source_value"])] = room_type
    return lookup


def find_unmapped_room_types(
    records: pd.DataFrame, map_rows: Iterable[Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """回傳紀錄中出現、但對照表沒有的 (map_source, source_value)，已排序、不重複。"""
    lookup = _map_lookup(map_rows)
    if records.empty:
        return []
    keys = set(_map_keys(records))
    return sorted(k for k in keys if k not in lookup)


def new_room_type_map_rows(unmapped: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    """新出現的來源房型值 → 待寫入 stats.room_type_map 的列（room_type 為 NULL = 排除）。"""
    return [
        {
            "source": source,
            "source_value": value,
            "room_type": None,
            "is_confirmed": False,
            "note": NEW_VALUE_NOTE,
        }
        for source, value in unmapped
    ]


def apply_room_type_map(
    records: pd.DataFrame, map_rows: Iterable[Mapping[str, Any]]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """依對照表加上統一房型欄位 room_type。

    - 對照鍵為 (map_source, room_type_raw；NULL 以 '(null)' 表示)
    - 對照表沒有的值 → 排除，計入 room_type_unmapped
    - 對照表 room_type 為 NULL → 排除，計入 room_type_excluded
    """
    lookup = _map_lookup(map_rows)
    out = records.copy()
    if out.empty:
        out["room_type"] = pd.Series(dtype="object")
        return out, {"room_type_unmapped": 0, "room_type_excluded": 0}

    keys = _map_keys(out)
    in_map = keys.map(lambda k: k in lookup).astype(bool)
    out["room_type"] = keys.map(lambda k: lookup.get(k)).astype("object")
    mapped = out["room_type"].notna()

    counts = {
        "room_type_unmapped": int((~in_map).sum()),
        "room_type_excluded": int((in_map & ~mapped).sum()),
    }
    return out[mapped].copy(), counts


# ---------------------------------------------------------------------------
# 2. 資料驗證
# ---------------------------------------------------------------------------
def validate_records(records: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """排除無效租金與缺 h3 的紀錄；坪數超出範圍只設為空值。

    每筆排除紀錄只計入第一個符合的原因（依下列順序），各原因加總 = 總排除筆數：
    - rent_missing：租金為空
    - rent_nonpositive：租金 <= 0
    - rent_out_of_range：租金不在 [MIN_RENT_TWD_PER_MONTH, MAX_RENT_TWD_PER_MONTH]
    - h3_missing：h3_r10 為空

    另回傳 area_invalid_set_null（非排除）：保留下來的紀錄中，坪數有值但不在
    [MIN_AREA_PING, MAX_AREA_PING]、因而被設為空值的筆數。
    """
    out = records.copy()
    rent = pd.to_numeric(out["rent_twd_per_month"], errors="coerce").astype("float64")
    area = pd.to_numeric(out["area_ping"], errors="coerce").astype("float64")
    h3 = out["h3_r10"]
    h3_missing = h3.isna() | (h3.astype("object").map(lambda v: isinstance(v, str) and not v))

    rent_missing = rent.isna()
    rent_nonpositive = ~rent_missing & (rent <= 0)
    rent_out_of_range = (
        ~rent_missing
        & ~rent_nonpositive
        & ((rent < MIN_RENT_TWD_PER_MONTH) | (rent > MAX_RENT_TWD_PER_MONTH))
    )
    rent_bad = rent_missing | rent_nonpositive | rent_out_of_range
    h3_drop = ~rent_bad & h3_missing
    keep = ~rent_bad & ~h3_missing

    area_invalid = area.notna() & ((area < MIN_AREA_PING) | (area > MAX_AREA_PING))

    counts = {
        "rent_missing": int(rent_missing.sum()),
        "rent_nonpositive": int(rent_nonpositive.sum()),
        "rent_out_of_range": int(rent_out_of_range.sum()),
        "h3_missing": int(h3_drop.sum()),
        "area_invalid_set_null": int((keep & area_invalid).sum()),
    }

    out["rent_twd_per_month"] = rent
    out["area_ping"] = area.mask(area_invalid)
    return out[keep].copy(), counts


# ---------------------------------------------------------------------------
# 3. h3 → 村里
# ---------------------------------------------------------------------------
def attach_village(
    records: pd.DataFrame, h3_map: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """依 geo.h3_r10（欄位 h3_r10、village_code）加上 village_code。

    回傳 (h3_records, village_records, counts)：
    - h3 不在網格表 → 兩張統計表都排除，計入 h3_not_in_grid
    - h3 在網格表但 village_code 為 NULL（中心點在市界外）→ 保留給 h3 表、
      不進村里表，計入 village_null
    """
    link = h3_map[["h3_r10", "village_code"]].drop_duplicates("h3_r10")
    village_by_h3 = dict(zip(link["h3_r10"], link["village_code"], strict=True))

    out = records.copy()
    in_grid = out["h3_r10"].map(lambda h: h in village_by_h3).astype(bool)
    out["village_code"] = out["h3_r10"].map(lambda h: village_by_h3.get(h)).astype("object")
    out["village_code"] = out["village_code"].where(out["village_code"].notna(), None)

    h3_records = out[in_grid].copy()
    has_village = h3_records["village_code"].notna()
    village_records = h3_records[has_village].copy()

    counts = {
        "h3_not_in_grid": int((~in_grid).sum()),
        "village_null": int((~has_village).sum()),
    }
    return h3_records, village_records, counts


# ---------------------------------------------------------------------------
# 4. 分組彙總
# ---------------------------------------------------------------------------
def aggregate_monthly(records: pd.DataFrame, unit_col: str) -> pd.DataFrame:
    """每 (source, month, unit_col, room_type) 一列的租金統計，不設樣本數門檻。

    - n：筆數
    - mean/median_rent_twd_per_month：租金平均/中位數（元/月）
    - n_with_area：坪數有效的筆數
    - mean/median_rent_twd_per_ping：租金/坪數 的平均/中位數（元/坪/月），
      僅計坪數有效者；n_with_area = 0 時為空值
    中位數於偶數筆時取中間兩數平均；金額只在最後四捨五入到小數 1 位。
    """
    keys = ["source", "month", unit_col, "room_type"]
    columns = keys + STAT_COLUMNS
    if records.empty:
        return pd.DataFrame(columns=columns)
    if records[keys].isna().any().any():
        raise ValueError(f"分組欄位 {keys} 不可有空值")

    work = records[keys].copy()
    work["rent"] = records["rent_twd_per_month"].astype("float64")
    area = records["area_ping"].astype("float64")
    work["rent_per_ping"] = work["rent"] / area  # 坪數為空 → NaN

    grouped = work.groupby(keys, sort=True, dropna=False)
    agg = grouped.agg(
        n=("rent", "size"),
        mean_rent_twd_per_month=("rent", "mean"),
        median_rent_twd_per_month=("rent", "median"),
        n_with_area=("rent_per_ping", "count"),
        mean_rent_twd_per_ping=("rent_per_ping", "mean"),
        median_rent_twd_per_ping=("rent_per_ping", "median"),
    ).reset_index()

    agg["n"] = agg["n"].astype("int64")
    agg["n_with_area"] = agg["n_with_area"].astype("int64")
    for col in (
        "mean_rent_twd_per_month",
        "median_rent_twd_per_month",
        "mean_rent_twd_per_ping",
        "median_rent_twd_per_ping",
    ):
        agg[col] = agg[col].astype("float64").round(MONEY_DECIMALS)
    return agg[columns]


# ---------------------------------------------------------------------------
# 輸出與摘要
# ---------------------------------------------------------------------------
def _json_value(value: Any) -> Any:
    """轉成可 JSON 序列化的值：日期 → ISO 字串、NaN/NA → None、numpy 數值 → Python 數值。"""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if not isinstance(value, str) and pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def to_json_rows(agg: pd.DataFrame, computed_at: datetime) -> list[dict[str, Any]]:
    """彙總結果 → 可直接 upsert 的 dict 列表（每次執行共用同一個 computed_at）。"""
    stamp = computed_at.isoformat()
    rows = []
    for record in agg.to_dict(orient="records"):
        row = {k: _json_value(v) for k, v in record.items()}
        row["computed_at"] = stamp
        rows.append(row)
    return rows


def n_by_month_room_type(records: pd.DataFrame) -> pd.DataFrame:
    """全市每 (source, month, room_type) 的筆數，欄位 n。"""
    keys = ["source", "month", "room_type"]
    if records.empty:
        return pd.DataFrame(columns=[*keys, "n"])
    return records.groupby(keys, sort=True).size().rename("n").reset_index()


def units_per_month(agg: pd.DataFrame, unit_col: str) -> pd.DataFrame:
    """每 (source, month) 有資料的空間單位數，欄位 n_units。"""
    keys = ["source", "month"]
    if agg.empty:
        return pd.DataFrame(columns=[*keys, "n_units"])
    return agg.groupby(keys, sort=True)[unit_col].nunique().rename("n_units").reset_index()
