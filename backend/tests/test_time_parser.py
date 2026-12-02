"""房東口語時段解析的測試（只測規則，不呼叫 LLM）。"""

import pytest

from app.agents.scheduler.time_parser import parse_availability


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("下午2點到5點", "14:00", "17:00"),
        ("週六下午2點到5點", "14:00", "17:00"),
        ("14:00-17:30", "14:00", "17:30"),
        ("2:30-4:00", "14:30", "16:00"),  # 沒寫上午下午的 1~7 點視為下午
        ("早上10點半到12點", "10:30", "12:00"),
        ("兩點半到四點", "14:30", "16:00"),
        ("下午三點～五點半", "15:00", "17:30"),
        ("中午12點到1點半", "12:00", "13:30"),
        ("十點到十二點", "10:00", "12:00"),
        ("晚上七點以後", "19:00", "21:00"),
        ("17:00 以後", "17:00", "21:00"),
        ("3點前", "09:00", "15:00"),
        ("週六下午都可以", "13:00", "18:00"),
    ],
)
def test_parses_common_phrases(text, start, end):
    result = parse_availability(text)
    assert result is not None
    assert (result["start"], result["end"]) == (start, end)
    assert result["source"] == "rule"


@pytest.mark.parametrize("text", ["整天都可以", "隨時", "看你方便"])
def test_anytime_phrases(text):
    result = parse_availability(text)
    assert result is not None
    assert result["source"] == "anytime"


@pytest.mark.parametrize("text", ["下週再說", "", "要問我老婆"])
def test_returns_none_when_unclear(text):
    assert parse_availability(text) is None
