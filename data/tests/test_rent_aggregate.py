"""etl/rent/aggregate.py 單元測試；預期值皆為手算。"""

import json
import math
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from etl.rent import aggregate as agg

M1 = date(2024, 1, 1)
M2 = date(2024, 2, 1)

MAP_ROWS = [
    {"source": "rental591", "source_value": "整層住家", "room_type": "整層住家"},
    {"source": "rental591", "source_value": "獨立套房", "room_type": "獨立套房"},
    {"source": "rental591", "source_value": "車位", "room_type": None},
    {"source": "lvr", "source_value": "(null)", "room_type": None},
    {"source": "lvr", "source_value": "分租雅房", "room_type": "雅房"},
]


def make_records(rows: list[dict]) -> pd.DataFrame:
    """建立符合 sources.py 契約的紀錄；未指定欄位給預設值。"""
    defaults = {
        "source": "rental591",
        "map_source": "rental591",
        "room_type_raw": "整層住家",
        "month": M1,
        "h3_r10": "h_a",
        "rent_twd_per_month": 20_000.0,
        "area_ping": 20.0,
    }
    full = [{"record_id": str(i), **defaults, **r} for i, r in enumerate(rows)]
    return pd.DataFrame(full)


def stat_row(df: pd.DataFrame, **keys) -> dict:
    mask = pd.Series(True, index=df.index)
    for k, v in keys.items():
        mask &= df[k] == v
    hit = df[mask]
    assert len(hit) == 1, f"預期 1 列，得到 {len(hit)}：{keys}"
    return hit.iloc[0].to_dict()


# ---------------------------------------------------------------------------
# 房型對照
# ---------------------------------------------------------------------------
def test_apply_room_type_map_excludes_unmapped_and_null():
    records = make_records(
        [
            {"room_type_raw": "整層住家"},
            {"room_type_raw": "獨立套房"},
            {"room_type_raw": "車位"},  # 對照為 NULL → 排除
            {"room_type_raw": "店面"},  # 對照表沒有 → 排除
            {"room_type_raw": None},  # rental591 '(null)' 不在對照表 → 排除
            {"map_source": "lvr", "room_type_raw": None},  # lvr '(null)' 對照為 NULL
            {"map_source": "lvr", "room_type_raw": "分租雅房"},
            {"map_source": "lvr", "room_type_raw": "整層住家"},  # lvr 沒有此值
        ]
    )
    out, counts = agg.apply_room_type_map(records, MAP_ROWS)
    assert out["record_id"].tolist() == ["0", "1", "6"]
    assert out["room_type"].tolist() == ["整層住家", "獨立套房", "雅房"]
    assert counts == {"room_type_unmapped": 3, "room_type_excluded": 2}


def test_apply_room_type_map_nan_raw_is_null():
    records = make_records([{"map_source": "lvr", "room_type_raw": float("nan")}])
    out, counts = agg.apply_room_type_map(records, MAP_ROWS)
    assert out.empty
    assert counts == {"room_type_unmapped": 0, "room_type_excluded": 1}


def test_find_unmapped_room_types_distinct_sorted():
    records = make_records(
        [
            {"room_type_raw": "店面"},
            {"room_type_raw": "店面"},
            {"room_type_raw": None},
            {"room_type_raw": "整層住家"},
            {"map_source": "lvr", "room_type_raw": "分層出租"},
        ]
    )
    unmapped = agg.find_unmapped_room_types(records, MAP_ROWS)
    assert unmapped == [("lvr", "分層出租"), ("rental591", "(null)"), ("rental591", "店面")]
    rows = agg.new_room_type_map_rows(unmapped)
    assert rows[0] == {
        "source": "lvr",
        "source_value": "分層出租",
        "room_type": None,
        "is_confirmed": False,
        "note": "新出現值，待確認",
    }


# ---------------------------------------------------------------------------
# 驗證
# ---------------------------------------------------------------------------
def test_validate_rent_bounds_and_reasons():
    records = make_records(
        [
            {"rent_twd_per_month": None},  # rent_missing
            {"rent_twd_per_month": 0.0},  # rent_nonpositive
            {"rent_twd_per_month": -5.0},  # rent_nonpositive
            {"rent_twd_per_month": 999.0},  # rent_out_of_range
            {"rent_twd_per_month": 1_000.0},  # 下界含端點 → 保留
            {"rent_twd_per_month": 500_000.0},  # 上界含端點 → 保留
            {"rent_twd_per_month": 500_001.0},  # rent_out_of_range
            {"h3_r10": None},  # h3_missing
            {"h3_r10": None, "rent_twd_per_month": None},  # 只計 rent_missing
            {"h3_r10": ""},  # 空字串視為缺 h3
        ]
    )
    valid, counts = agg.validate_records(records)
    assert valid["record_id"].tolist() == ["4", "5"]
    assert counts == {
        "rent_missing": 2,
        "rent_nonpositive": 2,
        "rent_out_of_range": 2,
        "h3_missing": 2,
        "area_invalid_set_null": 0,
    }


def test_validate_area_bounds_set_null_not_drop():
    records = make_records(
        [
            {"area_ping": 0.5},  # < 1 → 設為空值
            {"area_ping": 1.0},  # 下界含端點
            {"area_ping": 500.0},  # 上界含端點
            {"area_ping": 500.5},  # > 500 → 設為空值
            {"area_ping": None},  # 原本就空，不計入
            {"area_ping": 0.0, "rent_twd_per_month": None},  # 該筆已排除，不計入
        ]
    )
    valid, counts = agg.validate_records(records)
    assert valid["record_id"].tolist() == ["0", "1", "2", "3", "4"]
    areas = valid["area_ping"].tolist()
    assert math.isnan(areas[0]) and math.isnan(areas[3]) and math.isnan(areas[4])
    assert areas[1:3] == [1.0, 500.0]
    assert counts["area_invalid_set_null"] == 2
    assert counts["rent_missing"] == 1


# ---------------------------------------------------------------------------
# h3 → 村里
# ---------------------------------------------------------------------------
def test_attach_village_unknown_h3_and_null_village():
    h3_map = pd.DataFrame({"h3_r10": ["h_a", "h_b", "h_out"], "village_code": ["V1", "V2", None]})
    records = make_records(
        [
            {"h3_r10": "h_a"},
            {"h3_r10": "h_b"},
            {"h3_r10": "h_out"},  # 在網格但市界外 → 只進 h3 表
            {"h3_r10": "h_unknown"},  # 不在網格 → 兩表都排除
            {"h3_r10": "h_a"},
        ]
    )
    h3_records, village_records, counts = agg.attach_village(records, h3_map)
    assert h3_records["record_id"].tolist() == ["0", "1", "2", "4"]
    assert village_records["record_id"].tolist() == ["0", "1", "4"]
    assert village_records["village_code"].tolist() == ["V1", "V2", "V1"]
    assert h3_records["village_code"].iloc[2] is None
    assert counts == {"h3_not_in_grid": 1, "village_null": 1}


# ---------------------------------------------------------------------------
# 彙總
# ---------------------------------------------------------------------------
def _prepared(rows: list[dict]) -> pd.DataFrame:
    df = make_records(rows)
    df["room_type"] = df["room_type_raw"]
    return df


def test_aggregate_odd_median_and_per_ping_even_median():
    df = _prepared(
        [
            {"rent_twd_per_month": 10_000.0, "area_ping": 10.0},  # 1,000 元/坪
            {"rent_twd_per_month": 20_000.0, "area_ping": None},
            {"rent_twd_per_month": 40_000.0, "area_ping": 20.0},  # 2,000 元/坪
        ]
    )
    out = agg.aggregate_monthly(df, "h3_r10")
    r = stat_row(out, h3_r10="h_a")
    assert r["n"] == 3
    assert r["mean_rent_twd_per_month"] == 23_333.3  # 70,000 / 3 = 23,333.33…
    assert r["median_rent_twd_per_month"] == 20_000.0
    assert r["n_with_area"] == 2
    assert r["mean_rent_twd_per_ping"] == 1_500.0
    assert r["median_rent_twd_per_ping"] == 1_500.0  # 偶數筆取中間兩數平均


def test_aggregate_even_median_rent():
    df = _prepared(
        [
            {"rent_twd_per_month": 10_000.0, "area_ping": 8.0},  # 1,250
            {"rent_twd_per_month": 11_000.0, "area_ping": 10.0},  # 1,100
            {"rent_twd_per_month": 13_000.0, "area_ping": 10.0},  # 1,300
            {"rent_twd_per_month": 20_000.0, "area_ping": 16.0},  # 1,250
        ]
    )
    r = stat_row(agg.aggregate_monthly(df, "h3_r10"), h3_r10="h_a")
    assert r["n"] == 4
    assert r["mean_rent_twd_per_month"] == 13_500.0
    assert r["median_rent_twd_per_month"] == 12_000.0
    assert r["n_with_area"] == 4
    assert r["mean_rent_twd_per_ping"] == 1_225.0  # 4,900 / 4
    assert r["median_rent_twd_per_ping"] == 1_250.0  # (1,250 + 1,250) / 2


def test_aggregate_no_area_gives_null_per_ping():
    df = _prepared(
        [
            {"rent_twd_per_month": 12_000.0, "area_ping": None},
            {"rent_twd_per_month": 18_000.0, "area_ping": None},
        ]
    )
    r = stat_row(agg.aggregate_monthly(df, "h3_r10"), h3_r10="h_a")
    assert r["n"] == 2
    assert r["mean_rent_twd_per_month"] == 15_000.0
    assert r["n_with_area"] == 0
    assert math.isnan(r["mean_rent_twd_per_ping"])
    assert math.isnan(r["median_rent_twd_per_ping"])


def test_aggregate_groups_and_single_record_kept():
    df = _prepared(
        [
            {"month": M1, "h3_r10": "h_a", "room_type_raw": "整層住家"},
            {"month": M1, "h3_r10": "h_a", "room_type_raw": "獨立套房"},
            {"month": M2, "h3_r10": "h_a", "room_type_raw": "整層住家"},
            {"month": M1, "h3_r10": "h_b", "room_type_raw": "整層住家"},
            {"source": "rental591_history", "month": M1, "h3_r10": "h_a"},
        ]
    )
    out = agg.aggregate_monthly(df, "h3_r10")
    assert len(out) == 5  # 無樣本數門檻，n = 1 也保留
    assert out["n"].tolist() == [1, 1, 1, 1, 1]
    assert list(out.columns) == ["source", "month", "h3_r10", "room_type", *agg.STAT_COLUMNS]


def test_aggregate_rounds_only_at_end():
    # 10,000 + 10,000.06 + 10,000.06 = 30,000.12 → 平均 10,000.04 → 10,000.0
    # 若先把各筆四捨五入到小數 1 位再平均：(10,000 + 10,000.1 × 2) / 3 = 10,000.066… → 10,000.1
    df = _prepared(
        [
            {"rent_twd_per_month": 10_000.0, "area_ping": None},
            {"rent_twd_per_month": 10_000.06, "area_ping": None},
            {"rent_twd_per_month": 10_000.06, "area_ping": None},
        ]
    )
    r = stat_row(agg.aggregate_monthly(df, "h3_r10"), h3_r10="h_a")
    assert r["mean_rent_twd_per_month"] == 10_000.0
    assert r["median_rent_twd_per_month"] == 10_000.1


def test_aggregate_rejects_null_keys():
    df = _prepared([{"h3_r10": None}])
    with pytest.raises(ValueError):
        agg.aggregate_monthly(df, "h3_r10")


def test_aggregate_empty():
    empty = _prepared([{}]).iloc[0:0].rename(columns={"h3_r10": "village_code"})
    out = agg.aggregate_monthly(empty, "village_code")
    assert out.empty
    assert list(out.columns) == ["source", "month", "village_code", "room_type", *agg.STAT_COLUMNS]


# ---------------------------------------------------------------------------
# 端到端（純函式串接）與輸出
# ---------------------------------------------------------------------------
def test_pipeline_end_to_end_counts():
    h3_map = pd.DataFrame({"h3_r10": ["h_a", "h_out"], "village_code": ["V1", None]})
    records = make_records(
        [
            {"rent_twd_per_month": 10_000.0, "area_ping": 10.0},
            {"rent_twd_per_month": 30_000.0, "area_ping": 600.0},  # 坪數設空值
            {"h3_r10": "h_out", "rent_twd_per_month": 50_000.0},
            {"h3_r10": "h_zz"},  # 不在網格
            {"rent_twd_per_month": 900.0},  # 租金過低
            {"room_type_raw": "車位"},  # 房型排除
        ]
    )
    mapped, c1 = agg.apply_room_type_map(records, MAP_ROWS)
    valid, c2 = agg.validate_records(mapped)
    h3_rec, v_rec, c3 = agg.attach_village(valid, h3_map)
    v = stat_row(agg.aggregate_monthly(v_rec, "village_code"), village_code="V1")
    assert (c1["room_type_excluded"], c2["rent_out_of_range"], c3["h3_not_in_grid"]) == (1, 1, 1)
    assert c2["area_invalid_set_null"] == 1 and c3["village_null"] == 1
    assert v["n"] == 2 and v["n_with_area"] == 1
    assert v["mean_rent_twd_per_month"] == 20_000.0
    assert v["mean_rent_twd_per_ping"] == 1_000.0
    h_out = stat_row(agg.aggregate_monthly(h3_rec, "h3_r10"), h3_r10="h_out")
    assert h_out["n"] == 1


def test_to_json_rows_serializable():
    df = _prepared([{"area_ping": None}])
    out = agg.aggregate_monthly(df, "h3_r10")
    stamp = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    rows = agg.to_json_rows(out, stamp)
    json.dumps(rows)  # 不應拋錯
    assert rows[0]["month"] == "2024-01-01"
    assert rows[0]["n"] == 1 and isinstance(rows[0]["n"], int)
    assert rows[0]["mean_rent_twd_per_ping"] is None
    assert rows[0]["computed_at"] == stamp.isoformat()


def test_summaries():
    df = _prepared(
        [
            {"month": M1, "h3_r10": "h_a"},
            {"month": M1, "h3_r10": "h_b"},
            {"month": M1, "h3_r10": "h_b", "room_type_raw": "獨立套房"},
            {"month": M2, "h3_r10": "h_a"},
        ]
    )
    n_city = agg.n_by_month_room_type(df)
    assert n_city["n"].tolist() == [2, 1, 1]
    units = agg.units_per_month(agg.aggregate_monthly(df, "h3_r10"), "h3_r10")
    assert units["n_units"].tolist() == [2, 1]
