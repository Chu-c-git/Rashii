"""資料存取層。Agent 與工具只依賴 RentalRepository 介面，不關心資料來自檔案還是 Supabase。"""

import math
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Literal, Protocol, TypedDict

import h3
import httpx

from app.config import get_settings

H3_RESOLUTION = 10  # 與 data/etl 的六角網格（geo.h3_r10）一致
MIN_AREA_SAMPLES = 3  # 區域租金統計至少要幾筆樣本才採用
RECENT_MONTHS = 12  # 區域租金統計往回找幾個月
RING_STEP_M = 105  # 六角網格每外擴一圈至少涵蓋的距離（公尺），取臺北實際網格的保守值
PAGE_SIZE = 1000  # PostgREST 單次回傳上限（筆）
TAIPEI_TZ = timezone(timedelta(hours=8))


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


class ComparableRow(TypedDict):
    """一筆比較案例（stats.rent_comparables）加上與查詢點的距離。"""

    source: Literal["rental591", "rental591_history", "lvr"]  # 前兩者為刊登價，lvr 為成交價
    source_id: str  # 591 物件編號或實價登錄編號
    lat: float  # 緯度
    lng: float  # 經度
    distance_m: float  # 與查詢點的直線距離（公尺）
    address: str | None
    room_type: str  # 統一房型
    rent_twd_per_month: float  # 租金（元/月）
    area_ping: float | None  # 坪數（坪）
    floor: int | None  # 樓層；負數為地下樓層
    total_floors: int | None  # 總樓層
    building_type: str | None  # 建物型態
    building_age_years: float | None  # 屋齡（年）；591 歷史資料沒有
    event_date: str  # 刊登或成交日期（ISO 格式）；591 歷史資料只精確到月
    is_social_housing: bool  # 社會住宅包租代管案件


COMPARABLE_SELECT = ",".join(k for k in ComparableRow.__annotations__ if k != "distance_m")


class RentalRepository(Protocol):
    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
        include_social_housing: bool = False,
        exclude_591_id: str | None = None,
    ) -> list[ComparableRow]:
        """半徑內、近 N 個月的比較案例，由近到遠排序；查無案例回傳空列表。

        - room_type 是統一房型（整層住家、獨立套房、分租套房、雅房）；None 表示不限
        - 社會住宅租金明顯低於市價，預設排除
        - exclude_591_id：查詢物件自己的 591 編號，避免拿自己當比較案例
        """
        ...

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
        include_social_housing: bool = False,
        exclude_591_id: str | None = None,
    ) -> list[ComparableRow]:
        raise NotImplementedError("TODO(練習 9)")


class SupabaseRentalRepository:
    """透過 Supabase REST（PostgREST）唯讀查詢 data/etl 建好的資料表。

    用到的表：rental591.listings、rental591.listing_snapshots、stats.room_type_map、
    stats.rent_monthly_h3、stats.rent_monthly_village、stats.rent_comparables、geo.h3_r10。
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

    def _get_all(self, schema: str, table: str, params: dict[str, str]) -> list[dict]:
        """分頁讀完所有符合的列；params 的 order 必須能唯一排序。"""
        rows: list[dict] = []
        while True:
            page = self._get(
                schema, table, {**params, "limit": str(PAGE_SIZE), "offset": str(len(rows))}
            )
            rows += page
            if len(page) < PAGE_SIZE:
                return rows

    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
        include_social_housing: bool = False,
        exclude_591_id: str | None = None,
    ) -> list[ComparableRow]:
        if float(lat) == 0.0 and float(lng) == 0.0:
            return []
        # 先用 H3 網格快速篩選（多抓一圈避免漏掉邊緣），再算實際距離
        center = h3.latlng_to_cell(lat, lng, H3_RESOLUTION)
        cells = h3.grid_disk(center, math.ceil(radius_m / RING_STEP_M) + 1)
        params = {
            "h3_r10": f"in.({','.join(cells)})",
            "event_date": f"gte.{_months_ago(months).isoformat()}",
            "select": COMPARABLE_SELECT,
            "order": "source,source_id",
        }
        if room_type:
            params["room_type"] = f"eq.{room_type}"
        if not include_social_housing:
            params["is_social_housing"] = "is.false"

        # 呼叫端傳的是 Listing.source_id（如 R22484013），資料庫存的是數字部分
        exclude_id = str(exclude_591_id).strip().removeprefix("R").removeprefix("r")
        found: list[ComparableRow] = []
        for row in self._get_all("stats", "rent_comparables", params):
            if exclude_591_id and row["source"] != "lvr" and str(row["source_id"]) == exclude_id:
                continue
            r_lat, r_lng = row.get("lat"), row.get("lng")
            if r_lat is None or r_lng is None or (float(r_lat) == 0.0 and float(r_lng) == 0.0):
                continue
            distance = h3.great_circle_distance((lat, lng), (r_lat, r_lng), unit="m")
            if distance <= radius_m:
                found.append({**row, "distance_m": round(distance, 1)})
        return sorted(found, key=lambda r: r["distance_m"])

    def get_listing(self, listing_id: str) -> ListingInfo | None:
        # 591 物件編號可能寫成 R22408110（網址上的格式），資料庫存的是數字部分
        listing_id = str(listing_id).strip().removeprefix("R").removeprefix("r")
        if not listing_id.isdigit():
            return None  # 不是 591 編號（例如總控圖的 this-listing）就不查
        rows = self._get(
            "rental591",
            "listings",
            # post_id 才是 591 物件編號；listing_id 是資料庫內部流水號
            {"post_id": f"eq.{listing_id}", "select": "listing_id,post_id,kind,lat,lng,area_ping"},
        )
        if not rows:
            return None
        row = rows[0]
        snapshots = self._get(
            "rental591",
            "listing_snapshots",
            {
                "listing_id": f"eq.{row['listing_id']}",  # 快照用內部流水號關聯
                "select": "price_twd_per_month,status,crawled_at",
                "order": "crawled_at.desc",
                "limit": "1",
            },
        )
        latest = snapshots[0] if snapshots else {}
        info: ListingInfo = {
            "listing_id": str(row.get("post_id") or listing_id),  # 對外仍是 591 物件編號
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


def _months_ago(months: int) -> date:
    """往前推 N 個月的當月 1 日（台北時間）；用 1 日是因為 591 歷史資料只精確到月。"""
    today = datetime.now(UTC).astimezone(TAIPEI_TZ)
    index = today.year * 12 + today.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def get_rental_repository() -> RentalRepository | None:
    """依 .env 設定建立資料庫連線；沒有設定 SUPABASE_URL／SUPABASE_KEY 時回傳 None。"""
    settings = get_settings()
    if not (settings.supabase_url and settings.supabase_key):
        return None
    return SupabaseRentalRepository(settings.supabase_url, settings.supabase_key)
