"""etl.geo.h3grid 純函式測試：以小型合成多邊形驗證，不連網。"""

import geopandas as gpd
import h3
import pandas as pd
import pytest
from shapely import wkt as shapely_wkt
from shapely.geometry import LineString, Point, box

from etl.geo.h3grid import (
    assign_villages,
    cell_center,
    cell_polygon_ewkt,
    cell_polygon_wkt,
    cells_covering,
    cells_frame,
    grid_extent,
)

RES = 10
# 臺北車站附近約 1.0 × 1.1 公里的方框（WGS84，lng/lat）
WEST, SOUTH, EAST, NORTH = 121.510, 25.040, 121.520, 25.050
MID_LNG = (WEST + EAST) / 2


def _villages() -> gpd.GeoDataFrame:
    """把方框沿經度中線切成東西兩個「里」。"""
    return gpd.GeoDataFrame(
        {
            "village_code": ["6300000002", "6300000001"],
            "village_name": ["東里", "西里"],
            "district_name": ["甲區", "乙區"],
        },
        geometry=[box(MID_LNG, SOUTH, EAST, NORTH), box(WEST, SOUTH, MID_LNG, NORTH)],
        crs="EPSG:4326",
    )


def test_cells_covering_centers_inside_polygon():
    poly = box(WEST, SOUTH, EAST, NORTH)
    cells = cells_covering(poly, RES)
    # res10 單格約 0.015 平方公里，1.1 平方公里約 70 格
    assert 40 < len(cells) < 110
    assert cells == sorted(cells)
    assert all(h3.get_resolution(c) == RES for c in cells)
    for c in cells:
        lat, lng = cell_center(c)
        assert poly.covers(Point(lng, lat))


def test_cells_covering_empty_and_bad_type():
    assert cells_covering(box(0, 0, 1, 1).buffer(-1), RES) == []
    with pytest.raises(TypeError):
        cells_covering(LineString([(0, 0), (1, 1)]), RES)


def test_cell_center_matches_h3():
    cell = h3.latlng_to_cell(25.0478, 121.5170, RES)
    lat, lng = cell_center(cell)
    assert 25.04 < lat < 25.06 and 121.51 < lng < 121.52
    assert h3.latlng_to_cell(lat, lng, RES) == cell


def test_cell_polygon_wkt_lng_lat_order_and_closed():
    cell = h3.latlng_to_cell(25.0478, 121.5170, RES)
    wkt = cell_polygon_wkt(cell)
    poly = shapely_wkt.loads(wkt)
    assert poly.geom_type == "Polygon" and poly.is_valid
    coords = list(poly.exterior.coords)
    assert coords[0] == coords[-1]
    assert len(coords) == 7  # 六角形 6 點 + 閉合點
    # 第一個座標是經度（約 121.5），不是緯度
    assert all(121 < x < 122 and 25 < y < 26 for x, y in coords)
    lat, lng = cell_center(cell)
    assert poly.contains(Point(lng, lat))
    assert cell_polygon_ewkt(cell) == f"SRID=4326;{wkt}"


def test_grid_extent_buffers_in_meters():
    villages = _villages()
    extent = grid_extent(villages, buffer_m=100.0)
    assert extent.contains(box(WEST, SOUTH, EAST, NORTH))
    # 100 公尺約 0.0009 度（緯度）：外擴後北界應介於 +0.0008 ~ +0.0011 度
    assert NORTH + 0.0008 < extent.bounds[3] < NORTH + 0.0011
    with pytest.raises(ValueError):
        grid_extent(villages.set_crs(None, allow_override=True))


def test_assign_villages_point_in_polygon_and_outside():
    villages = _villages()
    cells = cells_covering(grid_extent(villages, buffer_m=100.0), RES)
    df = assign_villages(cells_frame(cells), villages)

    assert list(df["h3_r10"]) == cells  # 列順序不變、無重複
    inside = df[df["village_code"].notna()]
    outside = df[df["village_code"].isna()]
    assert len(outside) > 0  # 外擴帶內的網格中心點在「市界」外
    assert outside["district_name"].isna().all()
    # 缺值必須是 None（JSON null），不可是 NaN
    assert all(v is None for v in outside["village_code"])
    assert all(v is None for v in outside["district_name"])

    for r in inside.itertuples():
        expected = "6300000002" if r.lng > MID_LNG else "6300000001"
        if abs(r.lng - MID_LNG) > 1e-9:
            assert r.village_code == expected
        assert r.district_name == ("甲區" if r.village_code == "6300000002" else "乙區")
    for r in outside.itertuples():
        assert not box(WEST, SOUTH, EAST, NORTH).covers(Point(r.lng, r.lat))


def test_assign_villages_boundary_tie_picks_smaller_code():
    villages = _villages()
    # 中心點恰落在兩里共用邊界上
    df = assign_villages(pd.DataFrame({"lat": [25.045], "lng": [MID_LNG]}), villages)
    assert df.loc[0, "village_code"] == "6300000001"
    assert df.loc[0, "district_name"] == "乙區"


def test_assign_villages_reprojects_input_crs():
    villages = _villages().to_crs("EPSG:3826")
    df = assign_villages(
        cells_frame([h3.latlng_to_cell(25.045, 121.5125, RES)]),
        villages,
    )
    assert df.loc[0, "village_code"] == "6300000001"
