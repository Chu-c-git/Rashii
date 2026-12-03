"""建立比較案例表 stats.rent_comparables：591 爬蟲、591 歷史月快照、實價登錄。

用法（在 data/ 目錄，需先執行 sql/002_rent_comparables.sql）：
    uv run --frozen python -m etl.rent.build_comparables
    加 --dry-run 只計算並印出摘要，不寫入任何資料表
    加 --months N 調整保留最近幾個月的資料（預設 24）

任一來源更新後重跑。三個來源一律一起重建，591 爬蟲與歷史資料才能正確去重。
每個來源先 upsert 新資料，再刪除這次沒有更新到的舊列，中途失敗時表內仍有資料可查。
"""

import argparse
import json
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd

from etl.common.supabase_rest import SupabaseRest
from etl.rent import aggregate, comparables
from etl.rent.sources import (
    HISTORY_SCHEMA,
    HISTORY_VIEW,
    LIVE_SCHEMA,
    SOURCE_HISTORY,
    SOURCE_LIVE,
    month_range,
    to_taipei,
)

TABLE = "rent_comparables"
DEFAULT_MONTHS = 24  # 保留最近幾個月的資料
LISTING_SELECT = (
    "post_id,kind,address,lat,lng,area_ping,floor,total_floors,building_type,"
    "building_age_years,latest_price_twd_per_month,last_seen_at"
)
HISTORY_SELECT = (
    "listing_key,max_listing_id,period,lat,lng,h3_r10,rent_monthly,area_ping,floor,"
    "total_floors,building_type_label,listing_type_label"
)
RENTAL_SELECT = (
    "serial_no,addr_id,rent_date,floor_raw,total_floors,building_type,build_complete_date,"
    "building_area_m2,building_count,parking_count,rent_total_ntd,rental_type,rental_service,note"
)
ADDRESS_SELECT = "addr_id,address_norm,lat,lng,h3_r10"


def months_before(today: date, months: int) -> date:
    """往前推 N 個月的當月 1 日。"""
    index = today.year * 12 + today.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def load_records(
    client: SupabaseRest, since: date, today: date
) -> dict[str, tuple[pd.DataFrame, dict[str, int]]]:
    """讀取三個來源，回傳 {來源: (紀錄, 來源專屬的排除筆數)}。"""
    listings = list(
        client.select(
            LIVE_SCHEMA,
            "listings",
            LISTING_SELECT,
            filters={"last_seen_at": f"gte.{since.isoformat()}"},
            order="listing_id",
        )
    )
    live_ids = {str(li["post_id"]) for li in listings}
    # 逐月讀取，避免大 offset 分頁逾時
    history = [
        row
        for month in month_range(since, today.replace(day=1))
        for row in client.select(
            HISTORY_SCHEMA,
            HISTORY_VIEW,
            HISTORY_SELECT,
            filters={"period": f"eq.{month.isoformat()}"},
            order="listing_key",
        )
    ]
    rentals = client.select(
        comparables.SOURCE_LVR,
        "rental",
        RENTAL_SELECT,
        filters={"is_residential": "is.true", "rent_date": f"gte.{since.isoformat()}"},
        order="serial_no",
    )
    addresses = client.select(comparables.SOURCE_LVR, "address", ADDRESS_SELECT, order="addr_id")
    return {
        SOURCE_LIVE: (comparables.listings_to_comparables(listings), {}),
        SOURCE_HISTORY: comparables.history_to_comparables(history, live_ids),
        comparables.SOURCE_LVR: comparables.lvr_to_comparables(rentals, addresses),
    }


def run(dry_run: bool, months: int = DEFAULT_MONTHS) -> dict[str, Any]:
    computed_at = datetime.now(UTC)
    today = to_taipei(computed_at).date()
    since = months_before(today, months)
    summary: dict[str, Any] = {"dry_run": dry_run, "since": since.isoformat(), "sources": {}}

    with SupabaseRest() as client:
        loaded = load_records(client, since, today)
        map_rows = list(
            client.select(
                "stats",
                "room_type_map",
                select="source,source_value,room_type",
                order="source,source_value",
            )
        )
        # 先全部算完並檢查，再開始寫入
        rows_by_source: dict[str, list[dict[str, Any]]] = {}
        unmapped: list[tuple[str, str]] = []
        for source, (records, source_drops) in loaded.items():
            unmapped += aggregate.find_unmapped_room_types(records, map_rows)
            valid, drops = comparables.build_comparables(records, map_rows)
            rows = aggregate.to_json_rows(valid, computed_at)
            if not rows:
                raise RuntimeError(f"{source} 沒有任何有效紀錄，停止寫入以免清空既有資料")
            rows_by_source[source] = rows
            summary["sources"][source] = {
                "rows": len(rows),
                "drops": {k: n for k, n in {**source_drops, **drops}.items() if n},
                "rows_by_room_type": valid["room_type"].value_counts().to_dict(),
                "social_housing_rows": int(valid["is_social_housing"].sum()),
                "null_counts": {c: int(n) for c, n in valid.isna().sum().items() if n},
                "event_date_range": [
                    str(valid["event_date"].min()),
                    str(valid["event_date"].max()),
                ],
            }
        # room_type_map 的 source 只分 591 與 lvr，兩個 591 來源可能重複
        unmapped = sorted(set(unmapped))
        summary["new_room_type_values"] = [list(k) for k in unmapped]

        if not dry_run:
            if unmapped:
                client.upsert(
                    "stats",
                    "room_type_map",
                    aggregate.new_room_type_map_rows(unmapped),
                    on_conflict="source,source_value",
                    ignore_duplicates=True,
                )
            for source, rows in rows_by_source.items():
                client.upsert("stats", TABLE, rows, on_conflict="source,source_id", batch_size=1000)
                client.delete(
                    "stats",
                    TABLE,
                    {"source": f"eq.{source}", "computed_at": f"lt.{computed_at.isoformat()}"},
                )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="建立比較案例表（591 爬蟲、591 歷史、實價登錄）")
    parser.add_argument("--dry-run", action="store_true", help="只計算並印出摘要，不寫入")
    parser.add_argument("--months", type=int, default=DEFAULT_MONTHS, help="保留最近幾個月")
    args = parser.parse_args()
    run(args.dry_run, args.months)


if __name__ == "__main__":
    main()
