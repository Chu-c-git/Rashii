"""建立覆蓋臺北市的 H3 res10 網格，依中心點歸屬村里，寫入 geo.h3_r10 與 h3_r10.parquet。

範圍：全部村里聯集外擴 100 公尺（EPSG:3826 計算），取中心點落在範圍內的網格，
讓市界邊緣、可能涵蓋資料點的網格也被納入。中心點不在任何里內者 village_code 為 NULL。

前置：需先執行 etl.geo.fetch_village（geo.h3_r10.village_code 外鍵指向 geo.village）。
執行（於 data/）：uv run --frozen python -m etl.geo.build_h3_grid
"""

from datetime import UTC, datetime

import geopandas as gpd
import pandas as pd
from shapely import wkt as shapely_wkt

from etl.common.settings import PROCESSED_DIR
from etl.common.supabase_rest import SupabaseRest
from etl.geo.h3grid import (
    WGS84_CRS,
    assign_villages,
    cell_polygon_wkt,
    cells_covering,
    cells_frame,
    grid_extent,
)

H3_RES = 10
BUFFER_M = 100.0  # 市界外擴距離（公尺）
UPSERT_BATCH = 500

VILLAGE_PARQUET = PROCESSED_DIR / "village.parquet"
OUT_PARQUET = PROCESSED_DIR / "h3_r10.parquet"


def load_villages() -> gpd.GeoDataFrame:
    """優先讀本機 village.parquet；不存在時改從 geo.village 讀取。"""
    if VILLAGE_PARQUET.exists():
        gdf = gpd.read_parquet(VILLAGE_PARQUET)
        print(f"讀入 {VILLAGE_PARQUET}：{len(gdf)} 里")
        return gdf[["village_code", "district_name", "geometry"]]

    print(f"找不到 {VILLAGE_PARQUET}，改從 geo.village 讀取")
    with SupabaseRest() as db:
        # PostgREST 對 geometry 欄位預設回傳 GeoJSON 物件
        rows = list(
            db.select("geo", "village", "village_code,district_name,geom", order="village_code")
        )
    if not rows:
        raise RuntimeError("geo.village 為空，請先執行 etl.geo.fetch_village")
    gdf = gpd.GeoDataFrame.from_features(
        [
            {
                "type": "Feature",
                "geometry": r["geom"],
                "properties": {
                    "village_code": r["village_code"],
                    "district_name": r["district_name"],
                },
            }
            for r in rows
        ],
        crs=WGS84_CRS,
    )
    print(f"自 geo.village 讀入 {len(gdf)} 里")
    return gdf[["village_code", "district_name", "geometry"]]


def build_grid(villages: gpd.GeoDataFrame) -> pd.DataFrame:
    """產生網格並歸屬村里，回傳含 h3_r10、village_code、district_name、lat、lng、geom_wkt。"""
    extent = grid_extent(villages, BUFFER_M)
    cells = cells_covering(extent, H3_RES)
    print(f"範圍內 H3 res{H3_RES} 網格：{len(cells):,} 個")
    df = assign_villages(cells_frame(cells), villages)
    df["geom_wkt"] = [cell_polygon_wkt(c) for c in df["h3_r10"]]
    return df


def report(df: pd.DataFrame) -> None:
    n_null = int(df["village_code"].isna().sum())
    print(f"總網格數 {len(df):,}；village_code 為 NULL（中心點在市界外）{n_null:,}")
    print("各行政區網格數：")
    print(df["district_name"].fillna("(市界外)").value_counts().to_string())


def to_rows(df: pd.DataFrame) -> list[dict]:
    now = datetime.now(UTC).isoformat()
    return [
        {
            "h3_r10": r.h3_r10,
            "village_code": r.village_code,
            "district_name": r.district_name,
            "lat": float(r.lat),
            "lng": float(r.lng),
            "geom": f"SRID=4326;{r.geom_wkt}",
            "updated_at": now,
        }
        for r in df.itertuples(index=False)
    ]


def main() -> None:
    villages = load_villages()
    df = build_grid(villages)
    report(df)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out = gpd.GeoDataFrame(
        df.drop(columns="geom_wkt"),
        geometry=[shapely_wkt.loads(w) for w in df["geom_wkt"]],
        crs=WGS84_CRS,
    )
    out.to_parquet(OUT_PARQUET, index=False)
    print(f"已寫出 {OUT_PARQUET}")

    with SupabaseRest() as db:
        n = db.upsert("geo", "h3_r10", to_rows(df), on_conflict="h3_r10", batch_size=UPSERT_BATCH)
    print(f"已 upsert geo.h3_r10 {n:,} 筆")


if __name__ == "__main__":
    main()
