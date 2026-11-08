"""下載臺北市里界圖（data.taipei），轉 WGS84 後寫入 geo.village 與 data/processed/village.parquet。

來源：data.taipei「臺北市里界圖」（民政局），456 里，TWD97 / TM2（EPSG:3826）。
原始檔為 zip 內含 shapefile（G97_A_CAVLGE_P.*，.cpg 標示 UTF-8）。

欄位對應：
- village_code  ← CPTVID（官方 10 碼村里代碼，例如 6300500020）
- village_name  ← VNAME（里名）
- district_name ← TNAME（行政區名）
- area_m2       ← 於 EPSG:3826 以幾何重新計算（來源 AREA 欄與幾何不一致，不採用）

執行（於 data/）：uv run --frozen python -m etl.geo.fetch_village
"""

import zipfile
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import httpx
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from etl.common.settings import PROCESSED_DIR, RAW_DIR
from etl.common.supabase_rest import SupabaseRest

DATASET_ID = "6b17b31d-4e16-495e-95b1-9fd1f47c80d8"
RESOURCE_ID = "145e30da-58f3-45db-a125-8adc3fde2620"
DOWNLOAD_URL = f"https://data.taipei/api/dataset/{DATASET_ID}/resource/{RESOURCE_ID}/download"
METADATA_URL = f"https://data.taipei/api/frontstage/tpeod/dataset.view?id={DATASET_ID}"

RAW_VILLAGE_DIR = RAW_DIR / "village"
OUT_PARQUET = PROCESSED_DIR / "village.parquet"

SOURCE_CRS = "EPSG:3826"  # TWD97 / TM2；.prj 缺漏時採用
METRIC_CRS = "EPSG:3826"
WGS84_CRS = "EPSG:4326"

EXPECTED_VILLAGES = 456  # 臺北市里數
EXPECTED_DISTRICTS = 12  # 臺北市行政區數
UPSERT_BATCH = 50  # 里界多邊形較大，每批 50 筆避免 payload 過大
WKT_PRECISION = 7  # 小數位數（度），約 1 公分

FIELD_MAP = {"CPTVID": "village_code", "VNAME": "village_name", "TNAME": "district_name"}


def fetch_source_updated(client: httpx.Client) -> str | None:
    """從 data.taipei 中繼資料取得資源最後更新時間；失敗時回傳 None 不中斷流程。"""
    try:
        payload = client.get(METADATA_URL).raise_for_status().json()["payload"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        print(f"[warn] 無法取得中繼資料：{e}")
        return None
    for res in payload.get("resources") or []:
        if res.get("rid") == RESOURCE_ID and res.get("last_modified"):
            return str(res["last_modified"])
    return payload.get("metadata_changed")


def download_zip(client: httpx.Client, dest_dir: Path) -> Path:
    """下載原始 zip 至 dest_dir（檔名含下載日期），回傳檔案路徑。"""
    dest_dir.mkdir(parents=True, exist_ok=True)
    resp = client.get(DOWNLOAD_URL).raise_for_status()
    if not resp.content.startswith(b"PK"):
        raise RuntimeError(f"下載內容不是 zip（content-type={resp.headers.get('content-type')}）")
    path = dest_dir / f"village_{datetime.now(UTC):%Y%m%d}.zip"
    path.write_bytes(resp.content)
    print(f"已下載 {path}（{len(resp.content):,} bytes）")
    return path


def read_village_shapefile(zip_path: Path) -> gpd.GeoDataFrame:
    """直接從 zip 讀取 shapefile（不解壓），僅接受單一 .shp 圖層。"""
    with zipfile.ZipFile(zip_path) as zf:
        shps = [n for n in zf.namelist() if n.lower().endswith(".shp")]
        has_prj = any(n.lower().endswith(".prj") for n in zf.namelist())
    if len(shps) != 1:
        raise RuntimeError(f"zip 內應有 1 個 .shp，實際：{shps}")
    # 編碼交由 GDAL 依 .cpg 判斷（目前為 UTF-8）
    gdf = gpd.read_file(f"zip://{zip_path.as_posix()}!{shps[0]}")
    if gdf.crs is None or not has_prj:
        print(f"[warn] 缺少 .prj，假設為 {SOURCE_CRS}")
        gdf = gdf.set_crs(SOURCE_CRS, allow_override=True)
    print(f"讀入 {len(gdf)} 筆，CRS={gdf.crs.to_string()}，欄位={list(gdf.columns)}")
    return gdf


def to_multipolygon(geom: BaseGeometry) -> MultiPolygon:
    """修正無效幾何並統一為 MultiPolygon（丟棄修正後產生的線、點）。"""
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if isinstance(geom, Polygon):
        return MultiPolygon([geom])
    if isinstance(geom, MultiPolygon):
        return geom
    polys: list[Polygon] = []
    for part in getattr(geom, "geoms", []):
        if isinstance(part, Polygon):
            polys.append(part)
        elif isinstance(part, MultiPolygon):
            polys.extend(part.geoms)
    if not polys:
        raise ValueError(f"幾何修正後沒有多邊形：{geom.geom_type}")
    return MultiPolygon(polys)


def transform(raw: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """欄位對應、幾何修正、計算面積（平方公尺）並轉 WGS84。"""
    missing = set(FIELD_MAP) - set(raw.columns)
    if missing:
        raise RuntimeError(f"來源缺少欄位：{missing}")
    gdf = raw[[*FIELD_MAP, "geometry"]].rename(columns=FIELD_MAP)
    for col in FIELD_MAP.values():
        gdf[col] = gdf[col].astype(str).str.strip()

    gdf = gdf.to_crs(METRIC_CRS)
    gdf["geometry"] = gdf.geometry.apply(to_multipolygon)
    gdf["area_m2"] = gdf.geometry.area.round(2)
    gdf = gdf.to_crs(WGS84_CRS)
    gdf["geometry"] = gdf.geometry.apply(to_multipolygon)  # 投影後再確認一次有效性
    return gdf[["village_code", "village_name", "district_name", "area_m2", "geometry"]]


def sanity_check(gdf: gpd.GeoDataFrame) -> None:
    """檢查筆數、行政區數與代碼唯一性；代碼重複直接中止，其餘僅警告。"""
    if gdf["village_code"].duplicated().any():
        dup = gdf.loc[gdf["village_code"].duplicated(keep=False), "village_code"].tolist()
        raise RuntimeError(f"village_code 重複：{dup}")
    if (gdf["village_code"].str.len() != 10).any():
        raise RuntimeError("village_code 應為 10 碼")
    n, n_dist = len(gdf), gdf["district_name"].nunique()
    if n != EXPECTED_VILLAGES:
        print(f"[warn] 里數 {n} ≠ 預期 {EXPECTED_VILLAGES}")
    if n_dist != EXPECTED_DISTRICTS:
        print(f"[warn] 行政區數 {n_dist} ≠ 預期 {EXPECTED_DISTRICTS}")
    print(f"檢查通過：{n} 里、{n_dist} 區、總面積 {gdf['area_m2'].sum() / 1e6:.2f} 平方公里")
    print(gdf["district_name"].value_counts().to_string())


def to_rows(gdf: gpd.GeoDataFrame, source_updated: str | None) -> list[dict]:
    """轉為 PostgREST upsert 用的 dict，幾何以 EWKT 字串傳送。"""
    now = datetime.now(UTC).isoformat()
    wkts = shapely.to_wkt(gdf.geometry.to_numpy(), rounding_precision=WKT_PRECISION)
    return [
        {
            "village_code": r.village_code,
            "village_name": r.village_name,
            "district_name": r.district_name,
            "area_m2": float(r.area_m2),
            "geom": f"SRID=4326;{wkt}",
            "source_updated": source_updated,
            "updated_at": now,
        }
        for r, wkt in zip(gdf.itertuples(index=False), wkts, strict=True)
    ]


def main() -> None:
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        source_updated = fetch_source_updated(client)
        zip_path = download_zip(client, RAW_VILLAGE_DIR)
    print(f"來源更新時間：{source_updated}")

    gdf = transform(read_village_shapefile(zip_path))
    sanity_check(gdf)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    gdf.assign(source_updated=source_updated).to_parquet(OUT_PARQUET, index=False)
    print(f"已寫出 {OUT_PARQUET}")

    with SupabaseRest() as db:
        n = db.upsert(
            "geo",
            "village",
            to_rows(gdf, source_updated),
            on_conflict="village_code",
            batch_size=UPSERT_BATCH,
        )
    print(f"已 upsert geo.village {n} 筆")


if __name__ == "__main__":
    main()
