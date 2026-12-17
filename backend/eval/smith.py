"""LangSmith 端：建立資料集、跑 experiment（evaluate）、掃描已上傳的 runs 有沒有照片。

資料集只有文字欄位、照片張數與相對路徑，沒有照片內容。
"""

import json
import re
from collections.abc import Callable

from langsmith import Client, evaluate

from eval import metrics
from eval.arms import Cache, get_arm_b, get_arm_c, get_baseline, to_metric_estimate
from eval.dataset import DATASET_NAME, EvalListing

ARM_NAMES = {"A": "baseline", "B": "no-critic", "C": "full"}
ARM_GETTERS: dict[str, Callable] = {"A": get_baseline, "B": get_arm_b, "C": get_arm_c}


def ensure_dataset(client: Client, listings: list[EvalListing]) -> dict:
    """建立（或補齊）資料集；已存在的 example 以 source_id 判斷，不重複建立。"""
    if client.has_dataset(dataset_name=DATASET_NAME):
        dataset = client.read_dataset(dataset_name=DATASET_NAME)
    else:
        dataset = client.create_dataset(
            DATASET_NAME,
            description=(
                "30 筆台北 591 刊登（2026-12-16 蒐集）。輸入只有文字欄位與照片張數／相對路徑，"
                "沒有照片內容；標準答案 rent_ntd 是刊登開價（asking price），不是成交價。"
            ),
        )
    existing = {
        e.inputs["source_id"] for e in client.list_examples(dataset_id=dataset.id) if e.inputs
    }
    new = [item for item in listings if item.source_id not in existing]
    if new:
        client.create_examples(
            dataset_id=dataset.id,
            inputs=[item.inputs.langsmith_inputs() for item in new],
            outputs=[{"rent_ntd": item.rent_ntd} for item in new],
            metadata=[
                {
                    "room_type": item.inputs.room_type,
                    "district": item.district,
                    "mentions_social_housing": item.mentions_social_housing,
                }
                for item in new
            ],
        )
    return {"dataset_id": str(dataset.id), "name": DATASET_NAME, "created": len(new)}


def _target_output(arm: str, rec: dict) -> dict:
    est = rec.get("estimate") or {}
    out = {
        "low": est.get("low"),
        "point": est.get("point"),
        "high": est.get("high"),
        "confidence": est.get("confidence"),
        "insufficient_sample": est.get("insufficient_sample", False),
        "usable": to_metric_estimate(rec).usable,
        "error": rec.get("error"),
        "latency_s": rec.get("latency_s"),
    }
    if arm == "C":
        out.update(
            critic_verdict=rec.get("critic_verdict"),
            revision_count=rec.get("revision_count"),
            sent_back=rec.get("sent_back"),
            critic_history=rec.get("critic_history"),
            b_estimate=rec.get("b_estimate"),
        )
    return out


def _score(key: str, value) -> dict:
    return {"key": key, "score": value}


def ev_usable(outputs: dict, reference_outputs: dict) -> dict:
    return _score("usable", 1 if outputs.get("usable") else 0)


def ev_ape(outputs: dict, reference_outputs: dict) -> dict:
    if not outputs.get("usable"):
        return _score("ape", None)
    return _score("ape", metrics.ape(outputs["point"], reference_outputs["rent_ntd"]))


def ev_hit(outputs: dict, reference_outputs: dict) -> dict:
    if not outputs.get("usable"):
        return _score("interval_hit", None)
    hit = metrics.interval_hit(outputs["low"], outputs["high"], reference_outputs["rent_ntd"])
    return _score("interval_hit", 1 if hit else 0)


def ev_width(outputs: dict, reference_outputs: dict) -> dict:
    if not outputs.get("usable"):
        return _score("relative_width", None)
    return _score(
        "relative_width", metrics.relative_width(outputs["low"], outputs["point"], outputs["high"])
    )


def ev_critic_change(outputs: dict, reference_outputs: dict) -> dict:
    """只對被 Critic 退回的物件：1 = 誤差比 B 小、0 = 沒變、-1 = 變大。"""
    b = outputs.get("b_estimate")
    if not outputs.get("sent_back") or not b:
        return _score("critic_error_change_vs_b", None)
    actual = reference_outputs["rent_ntd"]
    c_est = metrics.Estimate(
        outputs.get("low"),
        outputs.get("point"),
        outputs.get("high"),
        outputs["insufficient_sample"],
    )
    b_est = metrics.Estimate(b["low"], b["point"], b["high"], b["insufficient_sample"])
    counts = metrics.critic_effect([(b_est, c_est, actual)])
    value = {"smaller": 1, "unchanged": 0, "larger": -1}.get(
        next(k for k, v in counts.items() if v)
    )
    return _score("critic_error_change_vs_b", value)


EVALUATORS = [ev_usable, ev_ape, ev_hit, ev_width, ev_critic_change]


def run_experiment(
    client: Client,
    arm: str,
    listings: list[EvalListing],
    cache: Cache,
    prefix: str,
    max_concurrency: int = 1,
):
    """對指定物件跑一組 experiment；target 內呼叫快取版的 arm 函式（沒快取才真的呼叫）。"""
    by_id = {item.source_id: item for item in listings}
    wanted = set(by_id)
    examples = [
        e
        for e in client.list_examples(dataset_name=DATASET_NAME)
        if e.inputs and e.inputs["source_id"] in wanted
    ]
    getter = ARM_GETTERS[arm]

    def target(inputs: dict) -> dict:
        return _target_output(arm, getter(by_id[inputs["source_id"]], cache))

    return evaluate(
        target,
        data=examples,
        evaluators=EVALUATORS,
        experiment_prefix=f"{prefix}-{arm}-{ARM_NAMES[arm]}",
        client=client,
        max_concurrency=max_concurrency,
        metadata={"arm": arm, "arm_name": ARM_NAMES[arm], "n_examples": len(examples)},
        description="ground truth rent_ntd is the 591 asking price, not a transaction price",
    )


_PATTERNS = {
    "data:image": re.compile(r"data:image", re.IGNORECASE),
    "base64,": re.compile(r"base64,", re.IGNORECASE),
    "long_base64_run": re.compile(r"[A-Za-z0-9+/]{200,}"),
}


def scan_project(client: Client, project_name: str) -> dict:
    """抓回專案內所有 run（含子 run），檢查 inputs／outputs／extra／error 有沒有照片痕跡。"""
    scanned = 0
    hits: list[dict] = []
    for run in client.list_runs(project_name=project_name):
        scanned += 1
        for part in ("inputs", "outputs", "extra", "error", "events", "serialized"):
            text = json.dumps(getattr(run, part, None), ensure_ascii=False, default=str)
            for name, pattern in _PATTERNS.items():
                if pattern.search(text):
                    hits.append(
                        {"run_id": str(run.id), "run_name": run.name, "part": part, "pattern": name}
                    )
    return {"project": project_name, "runs_scanned": scanned, "hits": hits}
