"""1. 空間鑑識 Agent：照片 → 結構化物件特徵（報告表 4）。"""

import json
import logging
import time

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.llm import get_llm
from app.agents.spatial.prompts import SYSTEM_PROMPT, build_recheck_prompt
from app.agents.state import FieldEvidence, Listing, PropertyFeatures, RentState
from app.tools.photo import PhotoError, prepare_photo

logger = logging.getLogger(__name__)


def normalize_photos(photos: list[str]) -> list[str]:
    """攤平被包成 JSON 陣列字串的照片（Studio 表單會把貼上的 ["..."] 整段當成一個字串）。"""
    result: list[str] = []
    for photo in photos:
        text = photo.strip()
        if text.startswith("["):
            try:
                items = json.loads(text)
            except json.JSONDecodeError:
                items = None
            if isinstance(items, list) and all(isinstance(i, str) for i in items):
                result.extend(items)
                continue
        result.append(photo)
    return result


def build_photo_content(photos: list[str]) -> tuple[list[dict], list[int]]:
    """組出 HumanMessage 的多模態內容，回傳 (內容, 無法使用的照片索引)。

    每張照片前標註「照片 N：」，讓 LLM 能填 source_photos；
    略過壞照片時 N 仍沿用原本的索引，才對得回 State 的 photos。
    """
    content: list[dict] = []
    rejected: list[int] = []
    for i, photo in enumerate(photos):
        try:
            data_url = prepare_photo(photo)
        except PhotoError as e:
            logger.warning("略過照片 %d：%s", i, e)
            rejected.append(i)
            continue
        content.append({"type": "text", "text": f"照片 {i}："})
        content.append({"type": "image_url", "image_url": data_url})
    return content, rejected


def rejected_photo_warnings(rejected: list[int]) -> list[str]:
    """告訴使用者哪幾張照片沒有用到（從第 1 張起算）；「請補」的用途見 failed_features。"""
    if not rejected:
        return []
    numbers = "、".join(str(i + 1) for i in rejected)
    return [f"第 {numbers} 張照片無法讀取，已略過；請補傳 JPG、PNG 或 WebP 照片，或略過"]


def failed_features(reason: str) -> PropertyFeatures:
    """Gemini 失敗時的降級輸出：特徵全空，流程照常往下走。

    訊息要保留「請補」：報告彙整靠這個關鍵字（PHOTO_REQUEST_KEYWORDS）請使用者重試，
    使用者略過時則列入待確認，不會默默忽略照片分析失敗。
    """
    return PropertyFeatures(
        warnings=[f"{reason}，未能分析照片，估價未參考屋況；請補傳照片重試，或略過"]
    )


EVIDENCE_FIELDS = tuple(n for n in PropertyFeatures.model_fields if n != "warnings")


def _read(item, key: str):
    """CriticIssue 物件與 dict 兩種形式都讀得到（State 經序列化後可能是 dict）。"""
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


def flagged_fields(feedback: list | None) -> dict[str, str]:
    """Critic 點名要重看的特徵欄位 → 說明；略過非 features 的項目與不存在的欄位名稱。"""
    flagged: dict[str, str] = {}
    for item in feedback or []:
        field = _read(item, "field")
        if _read(item, "target") == "features" and field in EVIDENCE_FIELDS:
            flagged[field] = _read(item, "message") or ""
    return flagged


def _merge_warnings(*groups: list[str]) -> list[str]:
    """依序合併警告並去除重複。"""
    return list(dict.fromkeys(w for group in groups for w in group))


def merge_recheck(
    previous: PropertyFeatures, new: PropertyFeatures, fields: list[str]
) -> PropertyFeatures:
    """被點名的欄位採用新結果，其餘欄位沿用上一輪，避免其他欄位被改壞。"""
    update = {name: getattr(new, name) for name in fields}
    update["warnings"] = _merge_warnings(previous.warnings, new.warnings)
    return previous.model_copy(update=update)


def keep_previous(previous: PropertyFeatures, reason: str, fields: list[str]) -> PropertyFeatures:
    """重看失敗：保留上一輪特徵並加警告。

    刻意不寫「請補」「補照」「請拍」：這些字會讓報告彙整向使用者要照片，
    但這裡問題出在重看的呼叫，補照片也沒有用。
    """
    warning = f"{reason}，未能重新確認 {'、'.join(fields)}，沿用上一輪結果"
    return previous.model_copy(update={"warnings": _merge_warnings(previous.warnings, [warning])})


LISTING_WARNING_PREFIX = "採用刊登資料"


def apply_listing(features: PropertyFeatures, listing: Listing | dict | None) -> PropertyFeatures:
    """刊登資料已寫明的坪數、樓層直接採用（信心 1.0、不需照片），優先於照片推估。

    警告只列出實際採用的欄位，且不含補照關鍵字；已有的同類警告會先移除，避免重複。
    """
    if isinstance(listing, dict):
        listing = Listing.model_validate(listing)
    if listing is None:
        return features
    update: dict = {}
    used: list[str] = []
    if listing.area_ping is not None:
        update["area_ping"] = FieldEvidence[float](value=listing.area_ping, confidence=1.0)
        used.append("坪數")
    if listing.floor is not None:
        update["housing_floor"] = FieldEvidence[int](value=listing.floor, confidence=1.0)
        used.append("樓層")
    if not used:
        return features
    kept = [w for w in features.warnings if not w.startswith(LISTING_WARNING_PREFIX)]
    update["warnings"] = [*kept, f"{LISTING_WARNING_PREFIX}：{'、'.join(used)}"]
    return features.model_copy(update=update)


def spatial_node(state: RentState) -> dict:
    """空間鑑識：呼叫 Gemini 看照片，回傳結構化的物件特徵。

    刊登資料（listing）的坪數、樓層優先於照片推估；所有回傳路徑（含 Gemini 失敗）都會套用。

    被 Critic 退回時（critic_feedback 有 target == "features" 的項目），
    只重看被點名的欄位，其餘沿用上一輪 features。

    TODO(練習 3 進階)：內部「感知→規劃→行動→觀察→反思」迴圈
      - 信心不足的欄位重看照片，最多 3 輪；仍不足就產生補件請求
      - 迴圈可以寫成這個 Agent 自己的 subgraph
    """
    features = _analyze_state(state)
    return {"features": apply_listing(features, state.get("listing"))}


def _analyze_state(state: RentState) -> PropertyFeatures:
    photos = normalize_photos(state.get("photos") or [])
    previous = state.get("features")
    if isinstance(previous, dict):
        previous = PropertyFeatures.model_validate(previous)
    flagged = flagged_fields(state.get("critic_feedback")) if previous is not None else {}
    fields = list(flagged)

    if not photos:
        if fields:
            return keep_previous(previous, "未提供照片", fields)
        return PropertyFeatures(warnings=["未提供照片，無法進行空間鑑識"])

    content, rejected = build_photo_content(photos)
    photo_warnings = rejected_photo_warnings(rejected)
    if not content:  # 沒有任何一張能用，不必呼叫 Gemini
        if fields:
            kept = keep_previous(previous, "沒有可用的照片", fields)
            return kept.model_copy(
                update={"warnings": _merge_warnings(photo_warnings, kept.warnings)}
            )
        return PropertyFeatures(warnings=photo_warnings)

    if fields:
        content = [{"type": "text", "text": build_recheck_prompt(flagged)}, *content]
    result = analyze_photos(content)
    if isinstance(result, str):  # 失敗原因
        if fields:
            features = keep_previous(previous, result, fields)
        else:
            features = failed_features(result)
    elif fields:
        features = merge_recheck(previous, result, fields)
    else:
        features = result
    if photo_warnings:
        features = features.model_copy(
            update={"warnings": _merge_warnings(photo_warnings, features.warnings)}
        )
    return features


def analyze_photos(content: list[dict]) -> PropertyFeatures | str:
    """呼叫 Gemini；成功回傳特徵，失敗回傳給使用者看的失敗原因，不丟例外。

    每次呼叫都記錄照片張數、耗時與 token 用量（只記數字，不記照片內容）。
    """
    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=content)]
    llm = get_llm(temperature=0).with_structured_output(PropertyFeatures)
    photo_count = sum(1 for part in content if part["type"] == "image_url")
    started = time.perf_counter()
    with get_usage_metadata_callback() as usage:  # 不改 invoke 的呼叫方式，token 由 callback 收集
        try:
            features = llm.invoke(messages)
        except Exception as e:  # 逾時、429、結構化輸出解析失敗的例外型別各不相同，一律降級
            _log_call("失敗", photo_count, started, usage.usage_metadata)
            logger.warning("空間鑑識呼叫 Gemini 失敗", exc_info=True)
            return _failure_reason(e)
    _log_call("完成", photo_count, started, usage.usage_metadata)
    if features is None:  # 模型沒有照結構化格式回答
        return "Gemini 沒有回傳可用的結果"
    return features


def _log_call(status: str, photo_count: int, started: float, usage: dict):
    """寫一行 INFO：照片張數、秒數、token；取不到 token（例如呼叫失敗）就省略。"""
    input_tokens = sum(u.get("input_tokens", 0) for u in usage.values())
    output_tokens = sum(u.get("output_tokens", 0) for u in usage.values())
    tokens = f"，input {input_tokens} / output {output_tokens} tokens" if usage else ""
    logger.info(
        "空間鑑識 Gemini 呼叫%s：%d 張照片，%.1f 秒%s",
        status,
        photo_count,
        time.perf_counter() - started,
        tokens,
    )


def _failure_reason(error: Exception) -> str:
    """給使用者看的失敗原因；完整錯誤只寫進 log。"""
    text = f"{type(error).__name__} {error}".lower()
    if "timeout" in text or "timed out" in text or "deadline" in text:
        return "Gemini 逾時"
    if "429" in text or "resource_exhausted" in text:
        return "Gemini 用量超過上限（429）"
    return "Gemini 呼叫失敗"
