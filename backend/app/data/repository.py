"""資料存取層。Agent 與工具只依賴 RentalRepository 介面，不關心資料來自檔案還是 Supabase。"""

from typing import Protocol


class RentalRepository(Protocol):
    def find_comparables(
        self,
        lat: float,
        lng: float,
        radius_m: int,
        months: int,
        room_type: str | None = None,
    ) -> list[dict]: ...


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


# 之後：class SupabaseRentalRepository — 用 PostGIS 的 ST_DWithin 做半徑查詢
