import pytest
from langchain_core.messages import SystemMessage

from app.agents.spatial.node import normalize_photos, spatial_node, to_data_url
from app.agents.spatial.prompts import SYSTEM_PROMPT
from app.agents.state import PropertyFeatures

PHOTOS = ["AAAA", "data:image/png;base64,BBBB"]  # 假的 base64，FakeLLM 不會解碼


class FakeLLM:
    def __init__(self, result):
        self.result = result
        self.messages = None

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        self.messages = messages  # 把送進來的訊息存起來，等一下檢查
        return self.result


def test_to_data_url_adds_prefix():
    assert to_data_url("AAAA") == "data:image/jpeg;base64,AAAA"


def test_to_data_url_keeps_existing_prefix():
    assert to_data_url("data:image/png;base64,BBBB") == "data:image/png;base64,BBBB"


@pytest.mark.parametrize(
    "photo",
    [
        '["data:image/webp;base64,UklG"]',  # Studio 表單誤貼整個 JSON 陣列
        "not base64!",
        "AAA",  # 長度不是 4 的倍數
        "data:image/webp;base64,@@@@",
        "data:image/webp,AAAA",  # 缺 ;base64
    ],
)
def test_to_data_url_rejects_invalid(photo):
    with pytest.raises(ValueError):
        to_data_url(photo)


def test_to_data_url_strips_whitespace():
    assert to_data_url("  AAAA\n") == "data:image/jpeg;base64,AAAA"


def test_normalize_photos_unwraps_json_array_string():
    wrapped = ['["data:image/webp;base64,AAAA", "BBBB"]', "CCCC"]
    assert normalize_photos(wrapped) == ["data:image/webp;base64,AAAA", "BBBB", "CCCC"]


def test_normalize_photos_keeps_broken_json():
    assert normalize_photos(['["AAAA']) == ['["AAAA']  # 留給 to_data_url 報錯


def test_wrapped_photo_reaches_llm(monkeypatch):
    _, fake = run_node(monkeypatch, ['["data:image/webp;base64,AAAA"]'])
    urls = [p["image_url"] for p in fake.messages[1].content if p["type"] == "image_url"]
    assert urls == ["data:image/webp;base64,AAAA"]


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
    assert urls == ["data:image/jpeg;base64,AAAA", "data:image/png;base64,BBBB"]


def test_returns_features(monkeypatch):
    out, _ = run_node(monkeypatch, PHOTOS)
    assert set(out) == {"features"}
    assert isinstance(out["features"], PropertyFeatures)


def test_no_photos(monkeypatch):
    out, fake = run_node(monkeypatch, [])
    assert fake.messages is None
    assert isinstance(out["features"], PropertyFeatures)
    assert out["features"].warnings
