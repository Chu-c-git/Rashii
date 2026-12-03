"""資料存取層。Agent 與工具只依賴 RentalRepository 介面，不關心資料來自檔案還是 Supabase。"""

from typing import Literal, Protocol, TypedDict

import h3
import httpx

from app.config import get_settings

H3_RESOLUTION = 10  # 與 data/etl 的六角網格（geo.h3_r10）一致
MIN_AREA_SAMPLES = 3  # 區域租金統計至少要幾筆樣本才採用
RECENT_MONTHS = 12  # 區域租金統計往回找幾個月


class ListingInfo(TypedDict, total=False):
    """單一 591 物件的基本資料（rental591.listings + 最新一筆 listing_snapshots）。"""

    listing_id: str
    lat: float  # 緯度
    lng: float  # 經度
    room_type: str | None  # 統一房型（stats.room_type_map）；對照不到為 None
    area_ping: float | None  # 坪數（坪）
    rent_twd_per_month: float | None  # 最新刊登租金（元/月）
    status: str | None  # 最新快照狀態，例如 'active'


class AreaRent(TypedDict):
    """物件所在區域、同房型的近期租金中位數。"""

    level: Literal["h3", "village"]  # 用的是六角網格還是整個里的統計
    month: str  # 統計月份（該月 1 日，ISO 格式）
    n: int  # 樣本數（筆）
    median_rent_twd_per_month: float  # 中位數租金（元/月）


class RentalRepository(Protocol):
    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
    ) -> list[dict]: ...

    def get_listing(self, listing_id: str) -> ListingInfo | None:
        """依 591 物件編號查位置、房型與最新租金；查無此物件回傳 None。"""
        ...

    def area_median_rent(self, lat: float, lng: float, room_type: str) -> AreaRent | None:
        """所在六角網格（樣本不足時退到所在里）同房型的近期租金中位數；都沒有回傳 None。"""
        ...


class RepositoryError(RuntimeError):
    """資料庫查詢失敗（網路、權限或設定問題）。"""


class FileRentalRepository:
    """POC 階段：讀取 data/processed/ 下的檔案。

    TODO(練習 9)：
      - __init__ 載入 Parquet/CSV（可用 pandas 或 duckdb，記得加進 pyproject 依賴）
      - find_comparables 用 haversine 距離篩選半徑內、近 N 個月的資料
    """

    def __init__(self, path: str):
        self.path = path

    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
    ) -> list[dict]:
        raise NotImplementedError("TODO(練習 9)")


class SupabaseRentalRepository:
    """透過 Supabase REST（PostgREST）唯讀查詢 data/etl 建好的資料表。

    用到的表：rental591.listings、rental591.listing_snapshots、stats.room_type_map、
    stats.rent_monthly_h3、stats.rent_monthly_village、geo.h3_r10。
    """

    def __init__(self, url: str, key: str, http: httpx.Client | None = None):
        self.base = f"{url.rstrip('/')}/rest/v1"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}"}
        self.http = http or httpx.Client(timeout=15.0)

    def _get(self, schema: str, table: str, params: dict[str, str]) -> list[dict]:
        try:
            resp = self.http.get(
                f"{self.base}/{table}",
                params=params,
                headers={**self.headers, "Accept-Profile": schema},
            )
        except httpx.HTTPError as exc:
            raise RepositoryError(f"查詢 {schema}.{table} 失敗：{exc}") from exc
        if resp.is_error:
            raise RepositoryError(f"查詢 {schema}.{table} 失敗：{resp.status_code} {resp.text}")
        return resp.json()

    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
    ) -> list[dict]:
        raise NotImplementedError("TODO(練習 9)：市場分析的比較案例查詢")

    def get_listing(self, listing_id: str) -> ListingInfo | None:
        rows = self._get(
            "rental591",
            "listings",
            {"listing_id": f"eq.{listing_id}", "select": "listing_id,kind,lat,lng,area_ping"},
        )
        if not rows:
            return None
        row = rows[0]
        snapshots = self._get(
            "rental591",
            "listing_snapshots",
            {
                "listing_id": f"eq.{listing_id}",
                "select": "price_twd_per_month,status,crawled_at",
                "order": "crawled_at.desc",
                "limit": "1",
            },
        )
        latest = snapshots[0] if snapshots else {}
        info: ListingInfo = {
            "listing_id": str(row["listing_id"]),
            "room_type": self._unify_room_type(row.get("kind")),
            "area_ping": row.get("area_ping"),
            "rent_twd_per_month": latest.get("price_twd_per_month"),
            "status": latest.get("status"),
        }
        if row.get("lat") is not None and row.get("lng") is not None:
            info["lat"], info["lng"] = float(row["lat"]), float(row["lng"])
        return info

    def _unify_room_type(self, kind: str | None) -> str | None:
        if not kind:
            return None
        rows = self._get(
            "stats",
            "room_type_map",
            {"source": "eq.rental591", "source_value": f"eq.{kind}", "select": "room_type"},
        )
        return rows[0]["room_type"] if rows else None

    def area_median_rent(self, lat: float, lng: float, room_type: str) -> AreaRent | None:
        cell = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
        found = self._latest_stat("rent_monthly_h3", "h3_r10", cell, room_type)
        if found:
            return {"level": "h3", **found}
        units = self._get("geo", "h3_r10", {"h3_r10": f"eq.{cell}", "select": "village_code"})
        village = units[0].get("village_code") if units else None
        if not village:
            return None
        found = self._latest_stat("rent_monthly_village", "village_code", village, room_type)
        return {"level": "village", **found} if found else None

    def _latest_stat(self, table: str, column: str, value: str, room_type: str) -> dict | None:
        rows = self._get(
            "stats",
            table,
            {
                column: f"eq.{value}",
                "room_type": f"eq.{room_type}",
                "select": "month,n,median_rent_twd_per_month",
                "order": "month.desc",
                "limit": str(RECENT_MONTHS),
            },
        )
        for row in rows:
            if row.get("median_rent_twd_per_month") is not None and row["n"] >= MIN_AREA_SAMPLES:
                return {
                    "month": str(row["month"]),
                    "n": int(row["n"]),
                    "median_rent_twd_per_month": float(row["median_rent_twd_per_month"]),
                }
        return None


def get_rental_repository() -> RentalRepository | None:
    """依 .env 設定建立資料庫連線；沒有設定 SUPABASE_URL／SUPABASE_KEY 時回傳 None。"""
    settings = get_settings()
    if not (settings.supabase_url and settings.supabase_key):
        return None
    return SupabaseRentalRepository(settings.supabase_url, settings.supabase_key)
