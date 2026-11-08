"""建立租金月統計：stats.rent_monthly_village 與 stats.rent_monthly_h3。

用法（在 data/ 目錄）：
    uv run --frozen python -m etl.rent.build_rent_monthly --source rental591_history|rental591|all
    加 --dry-run 只計算並印出摘要，不寫入任何資料表（含房型對照表）

流程：載入標準化紀錄 → 讀房型對照表 → 新出現的來源值以 room_type NULL 補進對照表
（不覆寫既有列）→ 套用對照 → 驗證 → 讀 geo.h3_r10 → 連結村里 → 彙總 →
每個來源先刪除兩張統計表中該來源的舊資料，再 upsert。
"""

import argparse
import json
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from etl.common.supabase_rest import SupabaseRest
from etl.rent import aggregate

SOURCES = ("rental591_history", "rental591")
UPSERT_BATCH_SIZE = 1000

VILLAGE_TABLE = "rent_monthly_village"
H3_TABLE = "rent_monthly_h3"


def _unpack(result: Any) -> tuple[pd.DataFrame, dict[str, Any]]:
    """sources.py 的 loader 回傳 DataFrame，剔除/摘要計數放在 df.attrs["stats"]。"""
    if isinstance(result, tuple):
        df, counts = result[0], (result[1] if len(result) > 1 else {})
        return df, dict(counts or {})
    return result, dict(result.attrs.get("stats") or {})


def load_records(
    client: SupabaseRest, sources: list[str]
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """呼叫 etl/rent/sources.py 的 loader，合併各來源的標準化紀錄。"""
    from etl.rent import sources as rent_sources  # 由另一支 ETL 提供，延後匯入

    loaders = {
        "rental591_history": rent_sources.load_rental591_history,
        "rental591": rent_sources.load_rental591_live,
    }
    frames: list[pd.DataFrame] = []
    loader_drops: dict[str, dict[str, Any]] = {}
    for source in sources:
        df, drops = _unpack(loaders[source](client))
        frames.append(df)
        loader_drops[source] = drops
    records = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return records, loader_drops


def _table_text(df: pd.DataFrame) -> str:
    """摘要用的表格文字（日期轉 ISO）。"""
    if df.empty:
        return "  (無資料)"
    out = df.copy()
    if "month" in out.columns:
        out["month"] = out["month"].map(lambda d: d.isoformat())
    return out.to_string(index=False)


def run(source_arg: str, dry_run: bool) -> dict[str, Any]:
    sources = list(SOURCES) if source_arg == "all" else [source_arg]
    computed_at = datetime.now(UTC)
    summary: dict[str, Any] = {"sources": sources, "dry_run": dry_run}

    with SupabaseRest() as client:
        records, loader_drops = load_records(client, sources)
        summary["input_rows"] = {s: int((records["source"] == s).sum()) for s in sources}
        summary["loader_drops"] = loader_drops

        # 房型對照：新出現的值補進對照表（ignore_duplicates，不覆寫人工維護的既有列）
        map_rows = list(
            client.select(
                "stats",
                "room_type_map",
                select="source,source_value,room_type",
                order="source,source_value",
            )
        )
        unmapped = aggregate.find_unmapped_room_types(records, map_rows)
        summary["new_room_type_values"] = [list(k) for k in unmapped]
        if unmapped and not dry_run:
            client.upsert(
                "stats",
                "room_type_map",
                aggregate.new_room_type_map_rows(unmapped),
                on_conflict="source,source_value",
                ignore_duplicates=True,
            )

        mapped, room_drops = aggregate.apply_room_type_map(records, map_rows)
        valid, valid_drops = aggregate.validate_records(mapped)

        h3_map = pd.DataFrame(
            list(client.select("geo", "h3_r10", select="h3_r10,village_code", order="h3_r10")),
            columns=["h3_r10", "village_code"],
        )
        h3_records, village_records, link_drops = aggregate.attach_village(valid, h3_map)

        drops = {**room_drops, **valid_drops, **link_drops}
        summary["drops"] = drops

        agg_village = aggregate.aggregate_monthly(village_records, "village_code")
        agg_h3 = aggregate.aggregate_monthly(h3_records, "h3_r10")
        village_rows = aggregate.to_json_rows(agg_village, computed_at)
        h3_rows = aggregate.to_json_rows(agg_h3, computed_at)

        written = {VILLAGE_TABLE: 0, H3_TABLE: 0}
        if not dry_run:
            for source in sources:
                v_rows = [r for r in village_rows if r["source"] == source]
                h_rows = [r for r in h3_rows if r["source"] == source]
                for table in (VILLAGE_TABLE, H3_TABLE):
                    client.delete("stats", table, {"source": f"eq.{source}"})
                written[VILLAGE_TABLE] += client.upsert(
                    "stats",
                    VILLAGE_TABLE,
                    v_rows,
                    on_conflict="source,month,village_code,room_type",
                    batch_size=UPSERT_BATCH_SIZE,
                )
                written[H3_TABLE] += client.upsert(
                    "stats",
                    H3_TABLE,
                    h_rows,
                    on_conflict="source,month,h3_r10,room_type",
                    batch_size=UPSERT_BATCH_SIZE,
                )
        summary["rows_computed"] = {VILLAGE_TABLE: len(village_rows), H3_TABLE: len(h3_rows)}
        summary["rows_written"] = written
        summary["records_in_h3_table"] = len(h3_records)
        summary["records_in_village_table"] = len(village_records)

    # 摘要表：全市（h3 表涵蓋的紀錄）各月 × 房型筆數；各月有資料的單位數
    n_city = aggregate.n_by_month_room_type(h3_records)
    units_v = aggregate.units_per_month(agg_village, "village_code").rename(
        columns={"n_units": "n_villages"}
    )
    units_h = aggregate.units_per_month(agg_h3, "h3_r10").rename(columns={"n_units": "n_h3"})
    units = units_h.merge(units_v, on=["source", "month"], how="left")
    if not units.empty:
        units["n_villages"] = units["n_villages"].fillna(0).astype("int64")

    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    print("\n全市各月 × 房型筆數（h3 表涵蓋的紀錄）：")
    print(_table_text(n_city))
    print("\n各月有資料的空間單位數：")
    print(_table_text(units))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="建立租金月統計（村里、H3 res10）")
    parser.add_argument("--source", required=True, choices=[*SOURCES, "all"])
    parser.add_argument("--dry-run", action="store_true", help="只計算並印出摘要，不寫入")
    args = parser.parse_args()
    run(args.source, args.dry_run)


if __name__ == "__main__":
    main()
