import logging

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.llm import get_llm
from app.agents.reporter.checks import check_photo_requests
from app.agents.spatial.node import normalize_photos, spatial_node
from app.agents.spatial.prompts import SYSTEM_PROMPT
from app.agents.state import CriticIssue, FieldEvidence, Listing, PropertyFeatures
from app.config import Settings
from tests.conftest import make_photo

PHOTOS = [make_photo(), make_photo("PNG")]


class FakeLLM:
    def __init__(self, result):
        self.result = result
        self.messages = None

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        self.messages = messages  # 把送進來的訊息存起來，等一下檢查
        return self.result


def test_normalize_photos_unwraps_json_array_string():
    wrapped = ['["data:image/webp;base64,AAAA", "BBBB"]', "CCCC"]
    assert normalize_photos(wrapped) == ["data:image/webp;base64,AAAA", "BBBB", "CCCC"]


def test_normalize_photos_keeps_broken_json():
    assert normalize_photos(['["AAAA']) == ['["AAAA']  # 留給 to_data_url 報錯


def test_wrapped_photo_reaches_llm(monkeypatch):
    _, fake = run_node(monkeypatch, [f'["{make_photo("WEBP")}"]'])
    urls = [p["image_url"] for p in fake.messages[1].content if p["type"] == "image_url"]
    assert len(urls) == 1 and urls[0].startswith("data:image/jpeg;base64,")


def run_node(monkeypatch, photos):
    """共用：換掉 LLM、執行 node，回傳 (輸出, fake)。"""
    fake = FakeLLM(result=PropertyFeatures())
    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: fake)
    out = spatial_node({"photos": photos})
    return out, fake


def test_system_prompt_first(monkeypatch):
    _, fake = run_node(monkeypatch, PHOTOS)
    assert isinstance(fake.messages[0], SystemMessage)
    assert fake.messages[0].content == SYSTEM_PROMPT


def test_photos_labeled_and_prefixed(monkeypatch):
    _, fake = run_node(monkeypatch, PHOTOS)
    parts = fake.messages[1].content  # HumanMessage 的 content 是一個 list
    texts = [p["text"] for p in parts if p["type"] == "text"]
    assert any("照片 0" in t for t in texts)
    assert any("照片 1" in t for t in texts)

    urls = [p["image_url"] for p in parts if p["type"] == "image_url"]
    assert len(urls) == 2
    assert all(u.startswith("data:image/jpeg;base64,") for u in urls)


def test_bad_photo_is_skipped_and_reported(monkeypatch):
    out, fake = run_node(monkeypatch, [PHOTOS[0], "not_base64!!", PHOTOS[1]])
    parts = fake.messages[1].content
    # 索引沿用原本的位置，source_photos 才對得回 State 的 photos
    assert [p["text"] for p in parts if p["type"] == "text"] == ["照片 0：", "照片 2："]
    warnings = out["features"].warnings
    assert len(warnings) == 1 and "第 2 張" in warnings[0]
    assert check_photo_requests(out["features"])  # 使用者看得到，也可以補傳


def test_all_bad_photos_skip_llm(monkeypatch):
    out, fake = run_node(monkeypatch, ["not_base64!!", "https://example.com/a.jpg"])
    assert fake.messages is None
    assert "第 1、2 張" in out["features"].warnings[0]


def test_returns_features(monkeypatch):
    out, _ = run_node(monkeypatch, PHOTOS)
    assert set(out) == {"features"}
    assert isinstance(out["features"], PropertyFeatures)


def test_no_photos(monkeypatch):
    out, fake = run_node(monkeypatch, [])
    assert fake.messages is None
    assert isinstance(out["features"], PropertyFeatures)
    assert out["features"].warnings


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError("The read operation timed out"), "逾時"),
        (RuntimeError("429 RESOURCE_EXHAUSTED"), "429"),
        (ValueError("Failed to parse PropertyFeatures"), "呼叫失敗"),
    ],
)
def test_llm_failure_degrades_to_empty_features(monkeypatch, error, reason):
    class BrokenLLM(FakeLLM):
        def invoke(self, messages):
            raise error

    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: BrokenLLM(None))
    features = spatial_node({"photos": PHOTOS})["features"]
    assert features.building_type.value is None
    assert reason in features.warnings[0]
    # 報告彙整要看得到這個失敗，並讓使用者重試
    assert check_photo_requests(features)[0]["gap"]["agent"] == "estimate"


def test_llm_returns_none_degrades(monkeypatch):
    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: FakeLLM(None))
    assert spatial_node({"photos": PHOTOS})["features"].warnings


def test_get_llm_uses_timeout_and_retries_from_settings(monkeypatch):
    settings = Settings(
        gemini_model="fake", google_api_key="fake", gemini_timeout_sec=7, gemini_max_retries=3
    )
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    llm = get_llm.__wrapped__()  # 跳過 lru_cache，避免影響其他測試
    assert (llm.timeout, llm.max_retries) == (7, 3)


# --- N1：被 Critic 退回時只重看被點名的欄位 ---


def previous_features() -> PropertyFeatures:
    return PropertyFeatures(
        building_type=FieldEvidence[str](value="公寓", confidence=0.4, source_photos=[0]),
        area_ping=FieldEvidence[float](value=8.0, confidence=0.55, source_photos=[1]),
        renovation_level=FieldEvidence[str](value="老舊", confidence=0.85, source_photos=[1, 3]),
        warnings=["舊警告"],
    )


def flagged(field="building_type", target="features"):
    return CriticIssue(
        target=target,
        code="low_feature_confidence",
        field=field,
        message=f"特徵「{field}」信心只有 0.40，請重看照片確認",
    )


def rerun_result() -> PropertyFeatures:
    """Gemini 重看的結果：被點名的欄位變高信心，其他欄位刻意給不同的值。"""
    return PropertyFeatures(
        building_type=FieldEvidence[str](value="電梯大樓", confidence=0.9, source_photos=[2]),
        area_ping=FieldEvidence[float](value=30.0, confidence=0.9, source_photos=[2]),
        renovation_level=FieldEvidence[str](value="新裝潢", confidence=0.9, source_photos=[2]),
        warnings=["舊警告", "新警告"],
    )


def run_recheck(monkeypatch, state_extra, result=None, llm=None):
    fake = llm or FakeLLM(result=result if result is not None else rerun_result())
    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: fake)
    out = spatial_node({"photos": PHOTOS, **state_extra})
    return out["features"], fake


def test_recheck_prompt_contains_flagged_field(monkeypatch):
    _, fake = run_recheck(
        monkeypatch, {"features": previous_features(), "critic_feedback": [flagged()]}
    )
    prompt = str(fake.messages[1].content)
    assert "building_type" in prompt and "信心只有 0.40" in prompt
    assert "area_ping" not in prompt  # 沒被點名的欄位不會出現在重看指示
    assert "照片 0：" in prompt  # 照片仍然照常送出


def test_recheck_keeps_unflagged_fields(monkeypatch):
    prev = previous_features()
    features, _ = run_recheck(monkeypatch, {"features": prev, "critic_feedback": [flagged()]})
    assert features.building_type.value == "電梯大樓"  # 被點名 → 新結果
    assert features.building_type.confidence == 0.9
    assert features.area_ping == prev.area_ping  # 其餘沿用上一輪
    assert features.renovation_level == prev.renovation_level
    assert features.warnings == ["舊警告", "新警告"]  # 去除重複


def test_recheck_accepts_dict_inputs(monkeypatch):
    prev = previous_features()
    features, _ = run_recheck(
        monkeypatch,
        {
            "features": prev.model_dump(),
            "critic_feedback": [flagged().model_dump()],
        },
    )
    assert features.building_type.value == "電梯大樓"
    assert features.area_ping == prev.area_ping


def test_recheck_ignores_market_and_unknown_fields(monkeypatch):
    feedback = [flagged(target="market"), flagged("no_such_field"), flagged("warnings")]
    features, fake = run_recheck(
        monkeypatch, {"features": previous_features(), "critic_feedback": feedback}
    )
    # 沒有可處理的項目 → 視為一般第一輪，不帶重看指示，整份採用新結果
    assert "重新判斷" not in str(fake.messages[1].content)
    assert features.area_ping.value == 30.0


def test_recheck_failure_keeps_previous_without_photo_request(monkeypatch):
    class BrokenLLM(FakeLLM):
        def invoke(self, messages):
            raise TimeoutError("timed out")

    prev = previous_features()
    features, _ = run_recheck(
        monkeypatch,
        {"features": prev, "critic_feedback": [flagged()]},
        llm=BrokenLLM(None),
    )
    assert features.building_type == prev.building_type
    assert features.area_ping == prev.area_ping
    assert "逾時" in features.warnings[-1] and "building_type" in features.warnings[-1]
    assert features.warnings[0] == "舊警告"
    assert check_photo_requests(features) == []  # 不會叫使用者補照片


def test_recheck_returns_none_keeps_previous(monkeypatch):
    prev = previous_features()
    features, _ = run_recheck(
        monkeypatch,
        {"features": prev, "critic_feedback": [flagged()]},
        llm=FakeLLM(None),
    )
    assert features.building_type == prev.building_type
    assert check_photo_requests(features) == []


# --- S3：採用刊登資料、temperature 0 ---


def run_with_listing(monkeypatch, listing, photos=PHOTOS, llm=None, **state):
    fake = llm or FakeLLM(result=rerun_result())
    calls = []

    def fake_get_llm(*args, **kwargs):
        calls.append(kwargs)
        return fake

    monkeypatch.setattr("app.agents.spatial.node.get_llm", fake_get_llm)
    out = spatial_node({"photos": photos, "listing": listing, **state})
    return out["features"], calls


def test_uses_temperature_zero(monkeypatch):
    _, calls = run_with_listing(monkeypatch, None)
    assert calls == [{"temperature": 0}]


def test_listing_values_override_photo_guess(monkeypatch):
    listing = Listing(source="591", area_ping=6.0, floor=3)
    features, _ = run_with_listing(monkeypatch, listing)
    assert features.area_ping.value == 6.0
    assert (features.area_ping.confidence, features.area_ping.source_photos) == (1.0, [])
    assert features.housing_floor.value == 3 and features.housing_floor.confidence == 1.0
    assert features.warnings.count("採用刊登資料：坪數、樓層") == 1
    assert features.building_type.value == "電梯大樓"  # 其他欄位仍來自照片
    assert check_photo_requests(features) == []


def test_listing_dict_names_only_fields_used(monkeypatch):
    features, _ = run_with_listing(monkeypatch, {"source": "591", "area_ping": 6.0})
    assert features.area_ping.value == 6.0
    assert features.warnings[-1] == "採用刊登資料：坪數"
    assert features.housing_floor.value is None


def test_null_listing_values_do_not_override(monkeypatch):
    features, _ = run_with_listing(monkeypatch, Listing(source="user", area_ping=None, floor=None))
    assert features.area_ping.value == 30.0  # 照片的結果不被 None 蓋掉
    assert not any("採用刊登資料" in w for w in features.warnings)


def test_listing_applies_when_gemini_fails(monkeypatch):
    class BrokenLLM(FakeLLM):
        def invoke(self, messages):
            raise TimeoutError("timed out")

    features, _ = run_with_listing(
        monkeypatch, Listing(source="591", area_ping=6.0), llm=BrokenLLM(None)
    )
    assert features.area_ping.value == 6.0
    assert "採用刊登資料：坪數" in features.warnings
    assert check_photo_requests(features)  # 照片分析失敗的重試請求仍在


def test_listing_applies_without_usable_photos(monkeypatch):
    for photos in ([], ["not_base64!!"]):
        features, _ = run_with_listing(monkeypatch, Listing(source="591", floor=5), photos=photos)
        assert features.housing_floor.value == 5
        assert features.warnings[-1] == "採用刊登資料：樓層"


def test_listing_warning_not_duplicated_on_recheck(monkeypatch):
    listing = Listing(source="591", area_ping=6.0)
    first, _ = run_with_listing(monkeypatch, listing)
    features, _ = run_with_listing(
        monkeypatch,
        listing,
        features=first,
        critic_feedback=[flagged("area_ping")],
    )
    assert features.area_ping.value == 6.0  # 被點名重看也不會蓋掉刊登值
    assert features.warnings.count("採用刊登資料：坪數") == 1


# --- S4：記錄 Gemini 耗時與 token ---


def test_logs_photo_count_seconds_and_tokens(monkeypatch, caplog):
    class UsageChat(GenericFakeChatModel):
        """用真正的 chat model 觸發 callback，確認 token 會被收集。"""

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            message = AIMessage(
                content="",
                response_metadata={"model_name": "fake"},
                usage_metadata={"input_tokens": 1200, "output_tokens": 80, "total_tokens": 1280},
            )
            return ChatResult(generations=[ChatGeneration(message=message)])

    class ChatBackedLLM(FakeLLM):
        def invoke(self, messages):
            UsageChat(messages=iter([])).invoke("hi")
            return self.result

    monkeypatch.setattr(
        "app.agents.spatial.node.get_llm", lambda *a, **k: ChatBackedLLM(PropertyFeatures())
    )
    with caplog.at_level(logging.INFO, logger="app.agents.spatial.node"):
        spatial_node({"photos": PHOTOS})
    line = next(r.getMessage() for r in caplog.records if "Gemini 呼叫完成" in r.getMessage())
    assert "2 張照片" in line and "input 1200 / output 80 tokens" in line and "秒" in line
    assert "base64" not in caplog.text  # 不記照片內容


def test_logs_duration_when_call_fails(monkeypatch, caplog):
    class BrokenLLM(FakeLLM):
        def invoke(self, messages):
            raise TimeoutError("timed out")

    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: BrokenLLM(None))
    with caplog.at_level(logging.INFO, logger="app.agents.spatial.node"):
        spatial_node({"photos": PHOTOS})
    line = next(r.getMessage() for r in caplog.records if "Gemini 呼叫失敗：" in r.getMessage())
    assert "2 張照片" in line and "秒" in line and "tokens" not in line
