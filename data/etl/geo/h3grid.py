"""H3 網格純函式：覆蓋範圍、網格中心、邊界 WKT、中心點歸屬村里。

全部為純函式（不讀檔、不連網），方便單元測試。
座標慣例：h3 回傳 (lat, lng)；WKT / shapely 一律 (lng lat)。
"""

import geopandas as gpd
import h3
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

METRIC_CRS = "EPSG:3826"  # TWD97 / TM2，以公尺計算距離與面積
WGS84_CRS = "EPSG:4326"


def grid_extent(villages: gpd.GeoDataFrame, buffer_m: float = 100.0) -> BaseGeometry:
    """所有村里聯集後外擴 buffer_m（公尺，於 EPSG:3826 計算），回傳 WGS84 幾何。

    外擴是為了把中心點落在市界外、但仍可能涵蓋邊界物件的網格納入。
    """
    if villages.crs is None:
        raise ValueError("villages 必須帶有 CRS")
    union_m = villages.to_crs(METRIC_CRS).union_all().buffer(buffer_m)
    return gpd.GeoSeries([union_m], crs=METRIC_CRS).to_crs(WGS84_CRS).iloc[0]


def cells_covering(polygon_wgs84: BaseGeometry, res: int) -> list[str]:
    """回傳中心點落在多邊形（WGS84）內的所有 H3 網格代碼，已排序。"""
    if not isinstance(polygon_wgs84, (Polygon, MultiPolygon)):
        raise TypeError(f"需為 Polygon / MultiPolygon，收到 {polygon_wgs84.geom_type}")
    if polygon_wgs84.is_empty:
        return []
    # h3 v4 的 geo_to_cells 接受 __geo_interface__（lng, lat 順序），以中心點包含判斷
    return sorted(h3.geo_to_cells(polygon_wgs84, res))


def cell_center(cell: str) -> tuple[float, float]:
    """網格中心 (lat, lng)，單位：度。"""
    lat, lng = h3.cell_to_latlng(cell)
    return lat, lng


def cell_polygon_wkt(cell: str) -> str:
    """網格邊界的 WKT POLYGON（lng lat 順序，環首尾閉合）。"""
    ring = [(lng, lat) for lat, lng in h3.cell_to_boundary(cell)]
    ring.append(ring[0])
    coords = ", ".join(f"{lng:.8f} {lat:.8f}" for lng, lat in ring)
    return f"POLYGON(({coords}))"


def cell_polygon_ewkt(cell: str) -> str:
    """網格邊界的 EWKT（SRID=4326），供 PostgREST 寫入 geometry 欄位。"""
    return f"SRID=4326;{cell_polygon_wkt(cell)}"


def cells_frame(cells: list[str]) -> pd.DataFrame:
    """網格代碼 → DataFrame（h3_r10、lat、lng 為網格中心，單位：度）。"""
    centers = [cell_center(c) for c in cells]
    return pd.DataFrame(
        {
            "h3_r10": cells,
            "lat": [lat for lat, _ in centers],
            "lng": [lng for _, lng in centers],
        }
    )


def assign_villages(cells_df: pd.DataFrame, villages: gpd.GeoDataFrame) -> pd.DataFrame:
    """依網格中心點所在村里（point-in-polygon）指派 village_code 與 district_name。

    - cells_df 需有 lat、lng 欄（網格中心，WGS84）
    - villages 需有 village_code、district_name、geometry（任意 CRS，會轉 WGS84）
    - 中心點不在任何村里內 → village_code / district_name 為 None
    - 中心點恰落在兩里共用邊界時，取 village_code 較小者，確保結果穩定
    回傳 cells_df 的副本並加上 village_code、district_name 兩欄，列順序不變。
    """
    vills = villages[["village_code", "district_name", "geometry"]].to_crs(WGS84_CRS)
    points = gpd.GeoDataFrame(
        {"_row": range(len(cells_df))},
        geometry=gpd.points_from_xy(cells_df["lng"], cells_df["lat"]),
        crs=WGS84_CRS,
    )
    joined = gpd.sjoin(points, vills, how="left", predicate="intersects")
    joined = joined.sort_values(["_row", "village_code"], na_position="last")
    joined = joined.drop_duplicates("_row", keep="first").set_index("_row").sort_index()

    out = cells_df.copy()
    inside = joined["village_code"].notna().to_numpy()
    # 以 object 欄位保存，缺值為 None（不是 NaN），方便直接序列化為 JSON null
    for col in ("village_code", "district_name"):
        values = joined[col].to_numpy(dtype=object)
        out[col] = pd.Series(
            [v if ok else None for v, ok in zip(values, inside, strict=True)],
            index=out.index,
            dtype=object,
        )
    return out
