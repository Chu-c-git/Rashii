"""把快取的三組結果彙整成指標：整體、共同可用子集、逐房型、配對 bootstrap、Critic 效果。"""

import csv
import json

from eval import metrics
from eval.arms import Cache, to_metric_estimate
from eval.dataset import EvalListing, cache_dir

ARM_KINDS = {"A": "baseline", "B": "arm_b", "C": "arm_c"}


def load_records(listings: list[EvalListing], cache: Cache | None = None) -> dict:
    """{arm: {source_id: 結果紀錄或 None}}；只讀快取。"""
    cache = cache or Cache()
    return {
        arm: {item.source_id: cache.get(kind, item.numeric_id) for item in listings}
        for arm, kind in ARM_KINDS.items()
    }


def build_summary(
    listings: list[EvalListing], records: dict, exclude_ids: frozenset[str] = frozenset()
) -> dict:
    """exclude_ids：敏感度分析要排除的物件（例如確認是社會住宅者）。"""
    items = [item for item in listings if item.source_id not in exclude_ids]
    est = {
        arm: {
            item.source_id: to_metric_estimate(records[arm].get(item.source_id)) for item in items
        }
        for arm in ARM_KINDS
    }
    actual = {item.source_id: float(item.rent_ntd) for item in items}
    ran = {
        arm: [i for i in items if records[arm].get(i.source_id) is not None] for arm in ARM_KINDS
    }
    common = [
        item.source_id
        for item in items
        if all(est[arm][item.source_id].usable for arm in ARM_KINDS)
    ]

    def arm_summary(arm: str, ids: list[str] | None = None) -> dict:
        pool = ids if ids is not None else [i.source_id for i in items]
        return metrics.summarize_arm([(est[arm][sid], actual[sid]) for sid in pool])

    out = {
        "n_listings": len(items),
        "n_with_results": {arm: len(ran[arm]) for arm in ARM_KINDS},
        "own_usable": {arm: arm_summary(arm) for arm in ARM_KINDS},
        "common_subset": {
            "n": len(common),
            "arms": {arm: arm_summary(arm, common) for arm in ARM_KINDS},
        },
    }

    def ape_of(arm, sid):
        return metrics.ape(est[arm][sid].point, actual[sid])

    out["paired_bootstrap_mape_diff"] = {}
    for name, (x, y) in {"A_minus_B": ("A", "B"), "B_minus_C": ("B", "C")}.items():
        ci = metrics.paired_bootstrap_ci([ape_of(x, s) - ape_of(y, s) for s in common])
        out["paired_bootstrap_mape_diff"][name] = (
            None
            if ci is None
            else {"mean": ci[0], "ci95_low": ci[1], "ci95_high": ci[2], "n": len(common)}
        )

    by_type: dict[str, dict] = {}
    for room_type in sorted({i.inputs.room_type for i in items}):
        ids = [i.source_id for i in items if i.inputs.room_type == room_type]
        by_type[room_type] = {
            "n": len(ids),
            "arms": {arm: arm_summary(arm, ids) for arm in ARM_KINDS},
        }
    out["per_room_type_small_n"] = by_type

    sent_back = [
        (est["B"][i.source_id], est["C"][i.source_id], actual[i.source_id])
        for i in items
        if (records["C"].get(i.source_id) or {}).get("sent_back")
    ]
    out["critic_effect_vs_b"] = {"n_sent_back": len(sent_back), **metrics.critic_effect(sent_back)}
    out["errors"] = {
        arm: [i.source_id for i in items if (records[arm].get(i.source_id) or {}).get("error")]
        for arm in ARM_KINDS
    }
    out["latency_s_mean"] = {
        arm: _mean(
            [r["latency_s"] for r in records[arm].values() if r and r.get("latency_s") is not None]
        )
        for arm in ARM_KINDS
    }
    return out


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def write_listing_csv(listings: list[EvalListing], records: dict) -> str:
    """逐物件結果（含地址，只放在不進版控的 data/processed/eval）。"""
    path = cache_dir() / "arms_per_listing.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "source_id",
                "room_type",
                "district",
                "rent_ntd",
                "arm",
                "low",
                "point",
                "high",
                "usable",
                "ape",
                "sent_back",
                "error",
                "latency_s",
            ]
        )
        for item in listings:
            for arm in ARM_KINDS:
                rec = records[arm].get(item.source_id)
                e = to_metric_estimate(rec)
                w.writerow(
                    [
                        item.source_id,
                        item.inputs.room_type,
                        item.district,
                        item.rent_ntd,
                        arm,
                        e.low,
                        e.point,
                        e.high,
                        e.usable,
                        metrics.ape(e.point, item.rent_ntd) if e.usable else "",
                        (rec or {}).get("sent_back", ""),
                        (rec or {}).get("error") or "",
                        (rec or {}).get("latency_s", ""),
                    ]
                )
    return str(path)


def dump_json(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
