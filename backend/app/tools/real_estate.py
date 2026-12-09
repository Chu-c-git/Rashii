"""市場分析工具：H3 逐圈比較案例查詢、全包雜費換算、規則式特徵調整與區間統計。

所有數值計算皆為純函式（無 I/O、無 LLM），未來可將 adjust_comparable / estimate_rent_range
替換為迴歸模型（如 Hedonic / Ridge Regression）而無需修改狀態圖或 State 契約。
"""

import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import h3

from app.data.repository import H3_RESOLUTION, RING_STEP_M, RentalRepository

# H3 六角網格放寬參數（每圈約 105 公尺）
DEFAULT_START_RINGS = 2
MAX_H3_RINGS = 6
MIN_COMPARABLES_REQUIRED = 5

# 全包月均雜費標準估算（元/月）；總計 2,400 元/月
STANDARD_UTILITY_FEES: dict[str, int] = {
    "水": 200,
    "電": 1200,
    "瓦斯": 300,
    "網路": 500,
    "管理費": 200,
}
ALL_FEE_KEYS = tuple(STANDARD_UTILITY_FEES)
FEE_ALIASES: dict[str, str] = {
    "水費": "水",
    "電費": "電",
    "瓦斯費": "瓦斯",
    "網路費": "網路",
    "第四台": "網路",
}

# 規則式特徵調整係數（皆為比例或邊際權重，上限避免極端值失真）
MAX_AREA_RATIO = 2.0  # 比較案例坪數與目標相差超過一倍（> 2x 或 < 0.5x）不納入
AREA_PING_WEIGHT = 0.8
MAX_AREA_ADJUST_RATIO = 0.30
AGE_RATE_PER_YEAR = 0.005  # 屋齡每差 1 年 ±0.5%
MAX_AGE_ADJUST_RATIO = 0.15
FLOOR_RATE_PER_LEVEL = 0.005  # 樓層每差 1 樓 ±0.5%
MAX_FLOOR_ADJUST_RATIO = 0.03
ELEVATOR_ADJUST_RATIO = 0.05  # 4 樓以上有無電梯 ±5%
ELEVATOR_MIN_FLOOR = 4
RENOVATION_ORDER: dict[str, int] = {"老舊": 0, "一般": 1, "新裝潢": 2}
RENOVATION_RATE_PER_LEVEL = 0.05  # 裝潢每差 1 級 ±5%
RENOVATION_NEW_MAX_AGE = 10  # 代理規則：屋齡 <= 10 年視為新裝潢
RENOVATION_OLD_MIN_AGE = 25  # 代理規則：屋齡 >= 25 年視為老舊
DEFAULT_RENOVATION_LEVEL = "一般"

# Critic 規則對齊常數（見 app/agents/critic/rules.py）
WIDE_INTERVAL_THRESHOLD = 0.30
WIDE_INTERVAL_MAX_CONFIDENCE = 0.65

SOURCE_LABEL_MAP: dict[str, str] = {
    "rental591": "591",
    "rental591_history": "591",
    "lvr": "實價登錄",
}


@dataclass(frozen=True)
class RentRangeEstimate:
    """分位數租金區間估算結果（單位：元/月）。"""

    low: int
    point: int
    high: int
    confidence: float
    insufficient_sample: bool


def rings_to_radius_m(rings: int) -> int:
    """將 H3 網格圈數換算為查詢半徑（公尺）。"""
    if rings < 1:
        raise ValueError(f"H3 圈數必須 >= 1，收到：{rings}")
    return rings * RING_STEP_M


def infer_room_type(building_type: str | None, area_ping: float | None) -> str | None:
    """依建物型態與坪數推估 stats 統一房型；無法明確對應時回傳 None（不限）。"""
    if building_type == "套房大樓":
        return "獨立套房"
    if area_ping is not None:
        if area_ping < 15:
            return "獨立套房"
        if area_ping >= 25:
            return "整層住家"
    return None


def filter_by_area(
    comparables: Iterable[Mapping[str, Any]],
    target_area_ping: float | None,
    max_ratio: float = MAX_AREA_RATIO,
) -> list[dict[str, Any]]:
    """排除與目標坪數差距過大（預設超過一倍）的比較案例，避免套房混入整層住家。"""
    if target_area_ping is None or target_area_ping <= 0:
        return [dict(c) for c in comparables]

    kept: list[dict[str, Any]] = []
    for comp in comparables:
        comp_area = comp.get("area_ping")
        if comp_area is None:
            kept.append(dict(comp))
            continue
        comp_val = float(comp_area)
        if comp_val <= 0:
            continue
        ratio = max(comp_val / target_area_ping, target_area_ping / comp_val)
        if ratio <= max_ratio:
            kept.append(dict(comp))
    return kept


def _parse_event_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    # 591 歷史資料可能只精確到月（YYYY-MM）
    if len(text) == 7 and text[4] == "-":
        text = f"{text}-01"
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _infer_has_elevator(row: Mapping[str, Any]) -> bool | None:
    if row.get("has_elevator") is not None:
        return bool(row["has_elevator"])
    btype = row.get("building_type")
    if btype == "電梯大樓":
        return True
    if btype == "公寓":
        return False
    return None


def _infer_comp_renovation_level(comp: Mapping[str, Any]) -> str:
    """決定比較案例的屋況等級：優先用原始欄位，缺失時以屋齡代理，再缺則用市場基準「一般」。"""
    explicit = str(comp.get("renovation_level") or "")
    if explicit in RENOVATION_ORDER:
        return explicit
    age = comp.get("building_age_years")
    if age is not None:
        age_val = float(age)
        if age_val <= RENOVATION_NEW_MAX_AGE:
            return "新裝潢"
        if age_val >= RENOVATION_OLD_MIN_AGE:
            return "老舊"
    return DEFAULT_RENOVATION_LEVEL


def row_to_comparable(row: Mapping[str, Any]) -> dict[str, Any]:
    """將 RentalRepository 回傳的 ComparableRow 轉為對齊 state.Comparable 的格式。"""
    raw_source = str(row.get("source") or "rental591")
    source_id = str(row.get("source_id") or row.get("id") or "")
    rent_raw = row.get("rent_twd_per_month") if "rent_twd_per_month" in row else row.get("rent")
    return {
        "id": f"{raw_source}:{source_id}",
        "source": SOURCE_LABEL_MAP.get(raw_source, "591"),
        "rent": int(round(float(rent_raw or 0))),
        "area_ping": float(row["area_ping"]) if row.get("area_ping") is not None else None,
        "distance_m": float(row["distance_m"]) if row.get("distance_m") is not None else None,
        "deal_date": _parse_event_date(row.get("event_date") or row.get("deal_date")),
        "building_age_years": (
            float(row["building_age_years"]) if row.get("building_age_years") is not None else None
        ),
        "floor": int(row["floor"]) if row.get("floor") is not None else None,
        "total_floors": int(row["total_floors"]) if row.get("total_floors") is not None else None,
        "room_type": row.get("room_type"),
        "building_type": row.get("building_type"),
        "has_elevator": _infer_has_elevator(row),
        "renovation_level": row.get("renovation_level"),
        "included_fees": row.get("included_fees"),
    }


def query_comparables(
    repo: RentalRepository,
    lat: float,
    lng: float,
    rings: int = DEFAULT_START_RINGS,
    months: int = 12,
    room_type: str | None = None,
    exclude_ids: Iterable[str] | None = None,
    max_age_diff: int | None = None,
    target_age_years: float | None = None,
    exclude_591_id: str | None = None,
) -> list[dict[str, Any]]:
    """透過 RentalRepository 查詢指定 H3 圈數的比較案例，並套用 Critic 過濾條件。"""
    radius_m = rings_to_radius_m(rings)
    raw_rows = repo.find_comparables(
        lat=lat,
        lng=lng,
        radius_m=radius_m,
        months=months,
        room_type=room_type,
        exclude_591_id=exclude_591_id,
    )
    excluded = set(exclude_ids or [])
    results: list[dict[str, Any]] = []
    for row in raw_rows:
        comp = row_to_comparable(row)
        if comp["id"] in excluded:
            continue
        comp_age = comp.get("building_age_years")
        if max_age_diff is not None and target_age_years is not None and comp_age is not None:
            if abs(comp_age - target_age_years) > max_age_diff:
                continue
        results.append(comp)
    return results


def query_nearby_areas(
    repo: RentalRepository,
    lat: float,
    lng: float,
    room_type: str | None,
    ring: int = 3,
    max_areas: int = 5,
) -> list[dict[str, Any]]:
    """查詢目標周邊 H3 網格的同房型租金中位數，供替代區域參考。"""
    query_type = room_type or "獨立套房"
    center = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
    cells = [center, *sorted(h3.grid_ring(center, ring))]
    seen: set[tuple[str, str, int]] = set()
    areas: list[dict[str, Any]] = []
    for idx, cell in enumerate(cells):
        c_lat, c_lng = h3.cell_to_latlng(cell)
        stat = repo.area_median_rent(c_lat, c_lng, query_type)
        if not stat:
            continue
        median_ntd = int(round(float(stat["median_rent_twd_per_month"])))
        sig = (stat["level"], stat["month"], median_ntd)
        if sig in seen:
            continue
        seen.add(sig)
        label = "目標所在生活圈" if idx == 0 else f"周邊第 {ring} 圈區域 {len(areas)}"
        areas.append(
            {
                "area": label,
                "level": stat["level"],
                "month": stat["month"],
                "n": stat["n"],
                "median_all_in": median_ntd,
            }
        )
        if len(areas) >= max_areas:
            break
    return areas


def _canonical_fees(fees: Iterable[str] | None) -> set[str]:
    if not fees:
        return set()
    result: set[str] = set()
    for raw in fees:
        text = str(raw).strip()
        if text == "全包":
            return set(ALL_FEE_KEYS)
        mapped = FEE_ALIASES.get(text, text)
        if mapped in STANDARD_UTILITY_FEES:
            result.add(mapped)
    return result


def normalize_all_in_rent(
    rent: int,
    target_included: Iterable[str] | None,
    comp_included: Iterable[str] | None,
) -> tuple[int, list[str]]:
    """全包基準對稱換算：目標有包而案例未包則加計；案例明確有包而目標未包則扣除。"""
    target_set = _canonical_fees(target_included)
    comp_has_info = comp_included is not None and len(list(comp_included)) > 0
    comp_set = _canonical_fees(comp_included) if comp_has_info else set()

    delta = 0
    added_parts: list[str] = []
    removed_parts: list[str] = []
    for key in ALL_FEE_KEYS:
        fee = STANDARD_UTILITY_FEES[key]
        if key in target_set and key not in comp_set:
            delta += fee
            added_parts.append(f"{key}+{fee}")
        elif comp_has_info and key in comp_set and key not in target_set:
            delta -= fee
            removed_parts.append(f"{key}-{fee}")

    notes: list[str] = []
    if added_parts:
        notes.append(f"補齊未含雜費（{'、'.join(added_parts)}）")
    if removed_parts:
        notes.append(f"扣除已含雜費（{'、'.join(removed_parts)}）")
    return max(0, rent + delta), notes


def _clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def adjust_comparable(
    comp: Mapping[str, Any],
    target_features: Mapping[str, Any],
    target_listing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """依全包雜費與屋況特徵差異，計算單筆案例的調整後全包租金（元/月）。"""
    listing = target_listing or {}
    base_rent = int(comp["rent"])
    normalized_rent, notes = normalize_all_in_rent(
        base_rent,
        target_included=listing.get("included_fees"),
        comp_included=comp.get("included_fees"),
    )
    adjusted = float(normalized_rent)

    # 1. 坪數調整
    t_area = target_features.get("area_ping")
    c_area = comp.get("area_ping")
    if t_area is not None and c_area is not None and c_area > 0:
        unit_rent = normalized_rent / c_area
        diff_ping = t_area - c_area
        if abs(diff_ping) >= 0.5:
            max_delta = normalized_rent * MAX_AREA_ADJUST_RATIO
            delta = _clamp(diff_ping * unit_rent * AREA_PING_WEIGHT, max_delta)
            adjusted += delta
            notes.append(f"坪數差異 {diff_ping:+.1f} 坪（{round(delta):+,d} 元）")

    # 2. 屋齡調整
    t_age = listing.get("age_years")
    c_age = comp.get("building_age_years")
    if t_age is not None and c_age is not None and abs(t_age - c_age) >= 1:
        ratio = _clamp((c_age - t_age) * AGE_RATE_PER_YEAR, MAX_AGE_ADJUST_RATIO)
        delta = normalized_rent * ratio
        adjusted += delta
        notes.append(f"屋齡差異 {t_age - c_age:+.0f} 年（{ratio:+.1%}）")

    # 3. 樓層調整
    t_floor = target_features.get("housing_floor")
    c_floor = comp.get("floor")
    if t_floor is not None and c_floor is not None and t_floor != c_floor:
        ratio = _clamp((t_floor - c_floor) * FLOOR_RATE_PER_LEVEL, MAX_FLOOR_ADJUST_RATIO)
        delta = normalized_rent * ratio
        adjusted += delta
        notes.append(f"樓層差異 {t_floor - c_floor:+d} 樓（{ratio:+.1%}）")

    # 4. 有無電梯調整（僅 4 樓以上影響顯著）
    t_elev = target_features.get("has_elevator")
    c_elev = comp.get("has_elevator")
    effective_floor = t_floor if t_floor is not None else c_floor
    if (
        t_elev is not None
        and c_elev is not None
        and t_elev != c_elev
        and effective_floor is not None
        and effective_floor >= ELEVATOR_MIN_FLOOR
    ):
        ratio = ELEVATOR_ADJUST_RATIO if t_elev else -ELEVATOR_ADJUST_RATIO
        adjusted += normalized_rent * ratio
        label = "目標有電梯" if t_elev else "目標無電梯"
        notes.append(f"{label}（{ratio:+.0%}）")

    # 5. 裝潢等級調整（案例缺失時以屋齡或「一般」代理）
    t_reno = RENOVATION_ORDER.get(str(target_features.get("renovation_level") or ""))
    c_reno_label = _infer_comp_renovation_level(comp)
    c_reno = RENOVATION_ORDER.get(c_reno_label)
    if t_reno is not None and c_reno is not None and t_reno != c_reno:
        ratio = (t_reno - c_reno) * RENOVATION_RATE_PER_LEVEL
        adjusted += normalized_rent * ratio
        notes.append(f"裝潢差異（比對案例 {c_reno_label}，{ratio:+.0%}）")

    if not notes:
        notes.append("條件相近，無須調整")

    return {
        **dict(comp),
        "adjusted_rent": max(0, int(round(adjusted))),
        "adjustment_notes": notes,
    }


def _quantile(sorted_vals: list[int], q: float) -> float:
    """線性內插分位數（0 <= q <= 1）。"""
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def estimate_rent_range(
    adjusted_rents: list[int],
    min_samples: int = MIN_COMPARABLES_REQUIRED,
) -> RentRangeEstimate:
    """由調整後租金清單計算 P25 / 中位數 / P75 區間與信心分數。"""
    if not adjusted_rents:
        return RentRangeEstimate(low=0, point=0, high=0, confidence=0.0, insufficient_sample=True)

    ordered = sorted(adjusted_rents)
    low = int(round(_quantile(ordered, 0.25)))
    point = int(round(_quantile(ordered, 0.50)))
    high = int(round(_quantile(ordered, 0.75)))
    low = min(low, point)
    high = max(high, point)

    insufficient = len(ordered) < min_samples
    if insufficient:
        confidence = round(min(0.45, 0.1 * len(ordered)), 2)
    else:
        rel_width = (high - low) / point if point > 0 else 1.0
        raw_conf = 0.85 - max(0.0, rel_width - 0.10) * 0.8
        if rel_width > WIDE_INTERVAL_THRESHOLD:
            raw_conf = min(raw_conf, WIDE_INTERVAL_MAX_CONFIDENCE)
        confidence = round(max(0.20, min(0.90, raw_conf)), 2)

    return RentRangeEstimate(
        low=low,
        point=point,
        high=high,
        confidence=confidence,
        insufficient_sample=insufficient,
    )


def compute_rent_cv(rents: Iterable[int | float]) -> float | None:
    """計算租金清單的變異係數（CV = 樣本標準差 / 平均數）；不足 2 筆或均價 <= 0 回傳 None。"""
    vals = [float(r) for r in rents if r is not None]
    if len(vals) < 2:
        return None
    mean_val = statistics.mean(vals)
    if mean_val <= 0:
        return None
    return round(statistics.stdev(vals) / mean_val, 4)


def filter_rent_outliers(
    comparables: Iterable[Mapping[str, Any]],
    rent_key: str = "adjusted_rent",
    iqr_multiplier: float = 1.5,
) -> list[dict[str, Any]]:
    """以四分位距（IQR）排除租金離群案例；不足 4 筆或無有效租金時原樣回傳。"""
    items = [dict(c) for c in comparables]
    rents = sorted(int(round(float(c[rent_key]))) for c in items if c.get(rent_key) is not None)
    if len(rents) < 4:
        return items

    q1 = _quantile(rents, 0.25)
    q3 = _quantile(rents, 0.75)
    iqr = q3 - q1
    lower = q1 - iqr_multiplier * iqr
    upper = q3 + iqr_multiplier * iqr
    return [
        c for c in items if c.get(rent_key) is not None and lower <= float(c[rent_key]) <= upper
    ]
