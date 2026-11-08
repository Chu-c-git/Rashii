"""Supabase PostgREST 精簡客戶端：分頁讀取（含重試）、批次 upsert、條件刪除。

- 以 Accept-Profile / Content-Profile 切換 schema（geo、stats、rental591、rental591_history、lvr）
- 幾何欄位寫入時傳 EWKT 字串，例如 "SRID=4326;MULTIPOLYGON(...)"
- 伺服器端不允許 aggregate，統計一律在本機計算
"""

import time
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from etl.common.settings import get_supabase_settings

PAGE_SIZE = 1000  # PostgREST 預設 max-rows


class SupabaseRest:
    def __init__(self, timeout_s: float = 120.0, max_retries: int = 5):
        s = get_supabase_settings()
        self._base = f"{s.url}/rest/v1"
        self._headers = {"apikey": s.secret, "Authorization": f"Bearer {s.secret}"}
        self._client = httpx.Client(timeout=timeout_s)
        self._max_retries = max_retries

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SupabaseRest":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """送出請求；5xx、429 與連線錯誤以指數退避重試，4xx 直接拋錯。"""
        last_err: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                resp = self._client.request(method, url, **kwargs)
                if resp.status_code < 500 and resp.status_code != 429:
                    if resp.is_error:
                        raise RuntimeError(f"{method} {url} -> {resp.status_code}: {resp.text}")
                    return resp
                last_err = RuntimeError(f"{resp.status_code}: {resp.text[:300]}")
            except httpx.TransportError as e:
                last_err = e
            time.sleep(2**attempt)
        raise RuntimeError(f"{method} {url} 重試 {self._max_retries} 次仍失敗：{last_err}")

    def select(
        self,
        schema: str,
        table: str,
        select: str = "*",
        filters: dict[str, str] | None = None,
        order: str | None = None,
    ) -> Iterator[dict]:
        """分頁讀取整張表/視圖。order 需能唯一排序（通常用主鍵），否則分頁可能重複/遺漏。"""
        params: dict[str, str] = {"select": select, **(filters or {})}
        if order:
            params["order"] = order
        headers = {**self._headers, "Accept-Profile": schema}
        offset = 0
        while True:
            page = self._request(
                "GET",
                f"{self._base}/{table}",
                params={**params, "offset": str(offset), "limit": str(PAGE_SIZE)},
                headers=headers,
            ).json()
            yield from page
            if len(page) < PAGE_SIZE:
                return
            offset += PAGE_SIZE

    def upsert(
        self,
        schema: str,
        table: str,
        rows: Sequence[dict],
        on_conflict: str,
        batch_size: int = 500,
        ignore_duplicates: bool = False,
    ) -> int:
        """批次 upsert；ignore_duplicates=True 時既有列不覆寫（用於人工維護的對照表）。"""
        resolution = "ignore-duplicates" if ignore_duplicates else "merge-duplicates"
        headers = {
            **self._headers,
            "Content-Profile": schema,
            "Content-Type": "application/json",
            "Prefer": f"resolution={resolution},return=minimal",
        }
        for i in range(0, len(rows), batch_size):
            self._request(
                "POST",
                f"{self._base}/{table}",
                params={"on_conflict": on_conflict},
                headers=headers,
                json=list(rows[i : i + batch_size]),
            )
        return len(rows)

    def delete(self, schema: str, table: str, filters: dict[str, str]) -> None:
        """條件刪除；filters 必填（PostgREST 語法，例如 {"source": "eq.rental591"}）。"""
        if not filters:
            raise ValueError("delete 必須提供 filters，避免整表刪除")
        headers = {**self._headers, "Content-Profile": schema, "Prefer": "return=minimal"}
        self._request("DELETE", f"{self._base}/{table}", params=filters, headers=headers)
