"""三組估價（A baseline、B 無 Critic、C 完整含 Critic）的執行與快取。

資訊對等：三組看到同樣的照片與刊登資訊（地址、坪數、樓層、屋齡、房型、租金含的費用），
都不知道租金。B 與 C 共用同一份空間鑑識輸出與座標（各只算一次，存在快取）；
C 從同一份 state 出發，走真正的估價主圖（市場分析 → Critic → 必要時再空間鑑識／市場分析）。
所有結果存在 data/processed/eval/，中斷後可續跑；use_cache=False 時忽略舊快取重算。
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field

from app.agents.graph import build_graph
from app.agents.llm import get_llm
from app.agents.market.graph import market_graph
from app.agents.spatial.node import spatial_node
from app.agents.state import PropertyFeatures
from app.tools.maps import get_maps_client
from app.tools.photo import prepare_photo
from eval import calls
from eval.dataset import EvalListing, ListingInputs, cache_dir, load_photo_data_urls
from eval.metrics import Estimate

_stopped = False
BACKOFF_SECONDS = (30, 60, 120)  # 遇到 429 時的等待秒數；仍失敗就停止整個實驗


class QuotaStop(RuntimeError):
    """Gemini 持續 429：停止實驗並回報部分結果，不硬打。"""


class BaselineEstimate(BaseModel):
    """baseline 的結構化輸出；金額單位皆為元/月。"""

    low: int = Field(description="合理月租區間下限（元/月）")
    point: int = Field(description="點估計（元/月）")
    high: int = Field(description="合理月租區間上限（元/月）")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    reasoning: str = Field("", description="簡短說明依據")


BASELINE_SYSTEM_PROMPT = """你是台北市租屋的估價員。根據使用者提供的照片與刊登資訊，
估計這個物件合理的月租金（元/月），並給出區間下限、點估計、區間上限。
你沒有任何市場資料庫，只能依照片與刊登資訊判斷。請只輸出結構化結果。"""


def baseline_prompt(inputs: ListingInputs) -> str:
    """baseline 的文字提示：只含刊登資訊，沒有租金。"""

    def show(value, unit=""):
        return "未載明" if value is None else f"{value}{unit}"

    fees = "、".join(inputs.included_fees) if inputs.included_fees else "無（皆另計）"
    return (
        "刊登資訊：\n"
        f"- 地址：{inputs.address}\n"
        f"- 房型：{inputs.room_type}\n"
        f"- 坪數：{show(inputs.area_ping, ' 坪')}\n"
        f"- 樓層：{show(inputs.floor, ' 樓')}\n"
        f"- 屋齡：{show(inputs.age_years, ' 年')}\n"
        f"- 租金已包含的費用：{fees}\n"
        "以下是物件照片，請估計合理月租金（元/月）。"
    )


@dataclass
class Cache:
    """檔案快取；use_cache=False 時讀取一律落空（仍會寫入新結果）。"""

    use_cache: bool = True
    root: Path | None = None

    def path(self, kind: str, key: str) -> Path:
        return (self.root or cache_dir()) / kind / f"{key}.json"

    def get(self, kind: str, key: str):
        p = self.path(kind, key)
        if self.use_cache and p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    def put(self, kind: str, key: str, value) -> None:
        p = self.path(kind, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def _is_quota_error(text: str) -> bool:
    """429、503、「高需求」等暫時性錯誤：不是模型的答案，不能存進快取，要等一下再試。"""
    low = text.lower()
    return (
        any(
            k in low
            for k in (
                "429",
                "resource_exhausted",
                "503",
                "unavailable",
                "high demand",
                "timeout",
                "timed out",
                "deadline",
            )
        )
        or "用量超過" in text
        or "逾時" in text
    )


def with_backoff(fn, is_quota_failure):
    """fn() 回傳結果；is_quota_failure(result) 為真就等待後重試，用完重試次數丟 QuotaStop。"""
    global _stopped
    if _stopped:
        raise QuotaStop("先前已因 Gemini 持續失敗而停止；不再呼叫")
    for wait in (*BACKOFF_SECONDS, None):
        result = fn()
        if not is_quota_failure(result):
            return result
        if wait is None:
            _stopped = True  # 之後的物件一律直接略過，避免繼續打 API
            raise QuotaStop("Gemini 持續回報 429／503／逾時，已停止；請稍後再續跑")
        time.sleep(wait)


def get_location(listing: EvalListing, cache: Cache) -> list[float] | None:
    """地址 → [緯度, 經度]；三組共用，只查一次。"""
    key = listing.numeric_id
    hit = cache.get("geocode", key)
    if hit is not None:
        return hit["location"]
    client = get_maps_client()
    point = client.geocode(listing.inputs.address) if client else None
    location = list(point) if point else None
    cache.put("geocode", key, {"location": location})
    return location


def get_spatial(listing: EvalListing, cache: Cache) -> dict:
    """B 與 C 共用的第一輪空間鑑識輸出（features 與耗時）。"""
    key = listing.numeric_id
    hit = cache.get("spatial", key)
    if hit is not None:
        return hit

    def run():
        started = time.perf_counter()
        state = {
            "photos": load_photo_data_urls(listing.inputs),
            "address": listing.inputs.address,
            "listing": listing.inputs.to_listing(),
        }
        with calls.labeled("spatial"):
            features = spatial_node(state)["features"]
        return features, time.perf_counter() - started

    features, seconds = with_backoff(run, lambda r: any("未能分析照片" in w for w in r[0].warnings))
    record = {"features": features.model_dump(mode="json"), "latency_s": round(seconds, 2)}
    cache.put("spatial", key, record)
    return record


def _estimate_dict(est) -> dict | None:
    if est is None:
        return None
    return {
        "low": est.low,
        "point": est.point,
        "high": est.high,
        "confidence": est.confidence,
        "insufficient_sample": est.insufficient_sample,
    }


def to_metric_estimate(rec: dict | None) -> Estimate:
    """結果紀錄 → metrics 用的 Estimate；沒有估價（失敗）就是不可用。"""
    e = (rec or {}).get("estimate")
    if not e:
        return Estimate()
    return Estimate(e["low"], e["point"], e["high"], e["insufficient_sample"])


def get_baseline(listing: EvalListing, cache: Cache) -> dict:
    """A：一次 Gemini 結構化輸出（照片＋刊登資訊 → 區間），沒有市場資料。"""
    key = listing.numeric_id
    hit = cache.get("baseline", key)
    if hit is not None:
        return hit
    inputs = listing.inputs
    content = [{"type": "text", "text": baseline_prompt(inputs)}]
    # 與空間鑑識相同的縮圖（長邊 1024 px），讓 A 與 B/C 看到同樣解析度的照片
    for i, url in enumerate(prepare_photo(u) for u in load_photo_data_urls(inputs)):
        content += [
            {"type": "text", "text": f"照片 {i}："},
            {"type": "image_url", "image_url": url},
        ]
    messages = [SystemMessage(content=BASELINE_SYSTEM_PROMPT), HumanMessage(content=content)]

    def run():
        started = time.perf_counter()
        try:
            with calls.labeled("baseline"):
                out = (
                    get_llm(temperature=0).with_structured_output(BaselineEstimate).invoke(messages)
                )
            err = None if out is not None else "Gemini 沒有回傳可用的結果"
        except Exception as exc:  # 逾時、429、解析失敗：記錄錯誤，不中斷整批
            out, err = None, f"{type(exc).__name__}: {str(exc)[:300]}"
        return out, err, time.perf_counter() - started

    out, err, seconds = with_backoff(run, lambda r: r[1] is not None and _is_quota_error(r[1]))
    estimate = None
    if out is not None:
        estimate = {
            "low": out.low,
            "point": out.point,
            "high": out.high,
            "confidence": out.confidence,
            "insufficient_sample": False,
        }
    record = {
        "arm": "A",
        "estimate": estimate,
        "reasoning": out.reasoning if out else None,
        "error": err,
        "latency_s": round(seconds, 2),
    }
    cache.put("baseline", key, record)
    return record


def _shared_state(listing: EvalListing, cache: Cache) -> dict:
    spatial = get_spatial(listing, cache)
    return {
        "address": listing.inputs.address,
        "listing": listing.inputs.to_listing(),
        "location": get_location(listing, cache),
        "features": PropertyFeatures.model_validate(spatial["features"]),
    }


def get_arm_b(listing: EvalListing, cache: Cache) -> dict:
    """B：空間鑑識（快取）→ 市場分析，第一輪估價，不經 Critic。"""
    key = listing.numeric_id
    hit = cache.get("arm_b", key)
    if hit is not None:
        return hit
    spatial = get_spatial(listing, cache)
    state = _shared_state(listing, cache)
    started = time.perf_counter()
    err = None
    result: dict = {}
    try:
        result = market_graph.invoke(state)
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc)[:300]}"
    seconds = time.perf_counter() - started
    record = {
        "arm": "B",
        "estimate": _estimate_dict(result.get("estimate")),
        "n_comparables": len(result.get("comparables") or []),
        "query_log": result.get("query_log") or [],
        "error": err,
        "spatial_latency_s": spatial["latency_s"],
        "latency_s": round(seconds + spatial["latency_s"], 2),
    }
    cache.put("arm_b", key, record)
    return record


def get_arm_c(listing: EvalListing, cache: Cache) -> dict:
    """C：從與 B 相同的 state（空間鑑識後）接上真正的估價主圖，含 Critic 退回迴圈。

    用 update_state(as_node="spatial") 讓主圖從 market 開始；Critic 退回 redo_features 時
    會真的再呼叫 Gemini 重看照片。
    """
    key = listing.numeric_id
    hit = cache.get("arm_c", key)
    if hit is not None:
        return hit
    spatial = get_spatial(listing, cache)
    b = get_arm_b(listing, cache)
    shared = _shared_state(listing, cache)
    state = {**shared, "photos": load_photo_data_urls(listing.inputs)}
    config = {"configurable": {"thread_id": f"eval-c-{key}-{time.time_ns()}"}}
    graph = build_graph(MemorySaver())
    started = time.perf_counter()
    err = None
    final: dict = {}
    first_market: dict = {}

    def run_graph():
        for update in graph.stream(None, config, stream_mode="updates"):
            if "market" in update and not first_market:
                first_market.update(update["market"])
        return graph.get_state(config).values

    try:
        graph.update_state(config, state, as_node="spatial")
        with calls.labeled("critic_loop"):
            final = with_backoff_graph(run_graph)
    except QuotaStop:
        raise
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc)[:300]}"
    seconds = time.perf_counter() - started
    history = final.get("critic_history") or []
    feedback = final.get("critic_feedback") or []
    record = {
        "arm": "C",
        "estimate": _estimate_dict(final.get("estimate")),
        "n_comparables": len(final.get("comparables") or []),
        "critic_verdict": final.get("critic_verdict"),
        "revision_count": final.get("revision_count", 0),
        "critic_history": history,
        "critic_codes": [getattr(i, "code", None) for i in feedback],
        "sent_back": int(final.get("revision_count", 0)) >= 1,
        "query_log": final.get("query_log") or [],
        "error": err,
        "b_estimate": b.get("estimate"),
        "first_round_estimate": _estimate_dict(first_market.get("estimate")),
        "first_round_matches_b": _estimate_dict(first_market.get("estimate")) == b.get("estimate"),
        "spatial_latency_s": spatial["latency_s"],
        "latency_s": round(seconds + spatial["latency_s"], 2),
    }
    cache.put("arm_c", key, record)
    return record


def with_backoff_graph(fn):
    """主圖內的空間鑑識重看遇到 429 時，錯誤會被吞成警告；這裡只處理丟出例外的情況。"""
    for wait in (*BACKOFF_SECONDS, None):
        try:
            return fn()
        except Exception as exc:
            if not _is_quota_error(f"{type(exc).__name__} {exc}") or wait is None:
                raise
            time.sleep(wait)
