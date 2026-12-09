"""real_estate 純函式與查詢包裝的單元測試（TDD）。"""

from datetime import date

import pytest

from app.data.repository import SupabaseRentalRepository
from app.tools.real_estate import (
    MAX_H3_RINGS,
    RING_STEP_M,
    STANDARD_UTILITY_FEES,
    adjust_comparable,
    compute_rent_cv,
    estimate_rent_range,
    filter_by_area,
    filter_rent_outliers,
    infer_room_type,
    normalize_all_in_rent,
    query_comparables,
    query_nearby_areas,
    rings_to_radius_m,
    row_to_comparable,
)


class FakeRepo:
    """測試用假 RentalRepository。"""

    def __init__(self, rows=None, areas=None):
        self.rows = rows or []
        self.areas = areas or {}
        self.calls: list[dict] = []

    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
        include_social_housing: bool = False,
        exclude_591_id: str | None = None,
    ) -> list[dict]:
        self.calls.append(
            {
                "lat": lat,
                "lng": lng,
                "radius_m": radius_m,
                "months": months,
                "room_type": room_type,
                "exclude_591_id": exclude_591_id,
            }
        )
        return list(self.rows)

    def area_median_rent(self, lat: float, lng: float, room_type: str):
        key = (round(lat, 3), round(lng, 3), room_type)
        return self.areas.get(key) or self.areas.get("default")


# ---------- 1. H3 圈數與房型推估 ----------


def test_rings_to_radius_m_and_validation():
    assert rings_to_radius_m(1) == RING_STEP_M
    assert rings_to_radius_m(2) == 2 * RING_STEP_M
    assert rings_to_radius_m(MAX_H3_RINGS) == MAX_H3_RINGS * RING_STEP_M
    with pytest.raises(ValueError):
        rings_to_radius_m(0)
    with pytest.raises(ValueError):
        rings_to_radius_m(-1)


def test_infer_room_type():
    assert infer_room_type("套房大樓", None) == "獨立套房"
    assert infer_room_type("公寓", 10.0) == "獨立套房"
    assert infer_room_type("電梯大樓", 22.0) is None
    assert infer_room_type(None, None) is None


# ---------- 2. ComparableRow 轉換與查詢過濾 ----------


def test_row_to_comparable_maps_sources_and_fields():
    lvr_row = {
        "source": "lvr",
        "source_id": "LVR-001",
        "lat": 24.99,
        "lng": 121.55,
        "distance_m": 150.4,
        "room_type": "獨立套房",
        "rent_twd_per_month": 15800.0,
        "area_ping": 9.5,
        "floor": 3,
        "total_floors": 5,
        "building_type": "公寓",
        "building_age_years": 25.0,
        "event_date": "2026-06-15",
        "is_social_housing": False,
    }
    comp = row_to_comparable(lvr_row)
    assert comp["id"] == "lvr:LVR-001"
    assert comp["source"] == "實價登錄"
    assert comp["rent"] == 15800
    assert comp["deal_date"] == date(2026, 6, 15)
    assert comp["has_elevator"] is False

    h591_row = {
        **lvr_row,
        "source": "rental591_history",
        "source_id": "999",
        "event_date": "2026-05",
    }
    comp2 = row_to_comparable(h591_row)
    assert comp2["id"] == "rental591_history:999"
    assert comp2["source"] == "591"
    assert comp2["deal_date"] == date(2026, 5, 1)


def test_query_comparables_applies_critic_filters():
    rows = [
        {
            "source": "lvr",
            "source_id": "1",
            "distance_m": 100.0,
            "rent_twd_per_month": 15000.0,
            "building_age_years": 10.0,
            "event_date": "2026-06-01",
        },
        {
            "source": "rental591",
            "source_id": "2",
            "distance_m": 150.0,
            "rent_twd_per_month": 16000.0,
            "building_age_years": 35.0,
            "event_date": "2026-06-01",
        },
        {
            "source": "lvr",
            "source_id": "3",
            "distance_m": 200.0,
            "rent_twd_per_month": 15500.0,
            "building_age_years": None,
            "event_date": "2026-06-01",
        },
    ]
    repo = FakeRepo(rows=rows)
    res = query_comparables(
        repo,
        lat=24.99,
        lng=121.55,
        rings=2,
        months=12,
        room_type="獨立套房",
        exclude_ids=["lvr:1"],
        max_age_diff=10,
        target_age_years=15.0,
        exclude_591_id="R999",
    )
    assert repo.calls[0]["radius_m"] == 2 * RING_STEP_M
    assert repo.calls[0]["exclude_591_id"] == "R999"
    # lvr:1 被 exclude_ids 排除；rental591:2 屋齡差 20 > 10 被排除；lvr:3 缺屋齡保留
    assert [c["id"] for c in res] == ["lvr:3"]


# ---------- 3. 全包雜費對稱換算 ----------


def test_normalize_all_in_rent_adds_when_target_includes_and_comp_does_not():
    rent, notes = normalize_all_in_rent(
        15000,
        target_included=["水", "電", "瓦斯", "網路", "管理費"],
        comp_included=None,
    )
    expected_add = sum(STANDARD_UTILITY_FEES.values())
    assert expected_add == 2400
    assert rent == 15000 + 2400
    assert any("補齊" in n for n in notes)


def test_normalize_all_in_rent_subtracts_only_explicit_comp_fees_when_target_excludes():
    # 目標沒包、案例也沒有標示 → 不扣
    rent_unknown, notes_unknown = normalize_all_in_rent(
        15000, target_included=[], comp_included=None
    )
    assert rent_unknown == 15000
    assert notes_unknown == []

    # 目標沒包、案例明確標示包水+網路 → 扣 200 + 500 = 700
    rent_known, notes_known = normalize_all_in_rent(
        15000, target_included=[], comp_included=["水", "網路"]
    )
    assert rent_known == 14300
    assert any("扣除" in n for n in notes_known)


# ---------- 4. 規則式特徵調整 ----------


def test_adjust_comparable_applies_available_features_and_skips_none():
    comp = {
        "id": "lvr:1",
        "source": "實價登錄",
        "rent": 15000,
        "area_ping": 10.0,
        "floor": 4,
        "building_age_years": 20.0,
        "has_elevator": False,
        "renovation_level": None,
        "included_fees": None,
    }
    target_features = {
        "area_ping": 12.0,  # +2 坪 → +1500 * 2 * 0.8 = +2400
        "housing_floor": 4,
        "has_elevator": True,  # 4 樓有電梯 vs 無電梯 → +5%
        "renovation_level": "新裝潢",  # 案例 20 年屋齡代理為「一般」→ +5%
    }
    target_listing = {"included_fees": [], "age_years": 10.0}  # 屋齡較新 10 年 → +5%
    adjusted = adjust_comparable(comp, target_features, target_listing)
    assert adjusted["adjusted_rent"] > 15000
    assert any("坪數" in n for n in adjusted["adjustment_notes"])
    assert any("電梯" in n for n in adjusted["adjustment_notes"])
    assert any("屋齡" in n for n in adjusted["adjustment_notes"])


# ---------- 5. 分位數區間統計與 Critic 規則相容 ----------


def test_estimate_rent_range_normal_and_confidence():
    rents = [15000, 15500, 16000, 16500, 17000]
    est = estimate_rent_range(rents)
    assert est.insufficient_sample is False
    assert est.low <= est.point <= est.high
    assert est.point == 16000
    assert est.low == 15500
    assert est.high == 16500
    assert est.confidence >= 0.7


def test_estimate_rent_range_wide_interval_lowers_confidence():
    # 相對寬度 (22000 - 12000) / 16000 = 0.625 > 0.30 → confidence 必須 < 0.70
    rents = [10000, 12000, 16000, 22000, 26000]
    est = estimate_rent_range(rents)
    assert est.insufficient_sample is False
    assert (est.high - est.low) / est.point > 0.30
    assert est.confidence < 0.70


def test_estimate_rent_range_insufficient_samples():
    est = estimate_rent_range([15000, 16000])
    assert est.insufficient_sample is True
    assert est.low <= est.point <= est.high

    empty = estimate_rent_range([])
    assert empty.insufficient_sample is True
    assert empty.low == empty.point == empty.high == 0


# ---------- 6. 周邊生活圈中位數查詢 ----------


def test_query_nearby_areas_collects_unique_areas():
    repo = FakeRepo(
        areas={
            "default": {
                "level": "village",
                "month": "2026-10-01",
                "n": 12,
                "median_rent_twd_per_month": 15800.0,
            }
        }
    )
    areas = query_nearby_areas(repo, lat=24.99, lng=121.55, room_type="獨立套房")
    assert len(areas) >= 1
    assert areas[0]["median_all_in"] == 15800


# ---------- 7. 房型推論與坪數差距過濾（M3） ----------


def test_infer_room_type_by_building_and_area():
    assert infer_room_type("套房大樓", 20.0) == "獨立套房"
    assert infer_room_type("公寓", 6.0) == "獨立套房"
    assert infer_room_type("電梯大樓", 30.0) == "整層住家"
    assert infer_room_type("公寓", 18.0) is None


def test_filter_by_area_excludes_30_ping_for_6_ping_studio_and_narrows_range():
    studios = [
        {"id": f"s{i}", "rent": 11000 + i * 500, "area_ping": 6.0 + i * 0.5} for i in range(5)
    ]
    whole_floors = [{"id": f"w{i}", "rent": 30000 + i * 2000, "area_ping": 30.0} for i in range(3)]
    mixed = studios + whole_floors

    unfiltered_est = estimate_rent_range([c["rent"] for c in mixed])
    filtered = filter_by_area(mixed, target_area_ping=6.0)
    filtered_est = estimate_rent_range([c["rent"] for c in filtered])

    assert all(c["area_ping"] <= 12.0 for c in filtered)
    assert len(filtered) == 5
    unfiltered_rel = (unfiltered_est.high - unfiltered_est.low) / unfiltered_est.point
    filtered_rel = (filtered_est.high - filtered_est.low) / filtered_est.point
    assert filtered_rel < unfiltered_rel


# ---------- 8. 屋況代理與價格影響（N5） ----------


def test_renovation_level_affects_point_estimate_when_comp_lacks_label():
    comps = [
        {
            "id": f"c{i}",
            "source": "591",
            "rent": 15000 + i * 200,
            "area_ping": 8.0,
            "building_age_years": 15.0,
            "renovation_level": None,
            "included_fees": [],
        }
        for i in range(5)
    ]
    new_adjusted = [
        adjust_comparable(c, {"area_ping": 8.0, "renovation_level": "新裝潢"}, {}) for c in comps
    ]
    old_adjusted = [
        adjust_comparable(c, {"area_ping": 8.0, "renovation_level": "老舊"}, {}) for c in comps
    ]
    new_est = estimate_rent_range([c["adjusted_rent"] for c in new_adjusted])
    old_est = estimate_rent_range([c["adjusted_rent"] for c in old_adjusted])
    assert new_est.point > old_est.point


# ---------- 9. 變異係數 CV 與 (0,0) 座標排除（M5） ----------


def test_compute_rent_cv():
    assert compute_rent_cv([15000]) is None
    assert compute_rent_cv([15000, 15000, 15000]) == 0.0
    cv = compute_rent_cv([14000, 15000, 16000])
    assert cv is not None and 0.05 < cv < 0.08


def test_supabase_repository_excludes_zero_zero_coordinates():
    class FakeResp:
        is_error = False

        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    class FakeHttp:
        def get(self, url, params=None, headers=None):
            return FakeResp(
                [
                    {"source": "lvr", "source_id": "ZERO", "lat": 0.0, "lng": 0.0},
                    {"source": "lvr", "source_id": "NONE", "lat": None, "lng": 121.55},
                    {"source": "lvr", "source_id": "OK", "lat": 24.99, "lng": 121.55},
                ]
            )

    repo = SupabaseRentalRepository("https://example.supabase.co", "key", http=FakeHttp())
    assert repo.find_comparables(0.0, 0.0, radius_m=500, months=12) == []
    rows = repo.find_comparables(24.99, 121.55, radius_m=500, months=12)
    assert [r["source_id"] for r in rows] == ["OK"]


# ---------- 10. IQR 離群租金排除（M6） ----------


def test_filter_rent_outliers_removes_extreme_rent():
    comps = [
        {"id": "c1", "adjusted_rent": 14500},
        {"id": "c2", "adjusted_rent": 15000},
        {"id": "c3", "adjusted_rent": 15200},
        {"id": "c4", "adjusted_rent": 15500},
        {"id": "c5", "adjusted_rent": 16000},
        {"id": "outlier", "adjusted_rent": 45000},
    ]
    cleaned = filter_rent_outliers(comps)
    assert [c["id"] for c in cleaned] == ["c1", "c2", "c3", "c4", "c5"]
    assert compute_rent_cv([c["adjusted_rent"] for c in cleaned]) < compute_rent_cv(
        [c["adjusted_rent"] for c in comps]
    )
