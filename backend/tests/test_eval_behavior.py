"""eval/behavior：檢查狀態的彙整規則與輔助函式（不連任何服務）。"""

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI

from eval.behavior.core import FAIL, NOT_VERIFIED, PASS, Checker, LLMProbe, find_key
from eval.behavior.run import headline
from eval.behavior.single import _taipei_to_utc


def make_case(group, checks):
    """checks：{名稱: [每次執行的狀態]}，依 aggregate() 的規則決定整體狀態。"""
    out = {}
    for name, statuses in checks.items():
        final = FAIL if FAIL in statuses else NOT_VERIFIED if NOT_VERIFIED in statuses else PASS
        out[name] = {"status": final, "run_statuses": statuses}
    return {"agent": "X", "group": group, "checks": out, "latency_s": [10.0, 20.0]}


def test_checker_records_pass_fail_and_not_verified():
    ck = Checker("T-1")
    ck.ok("a", "q", True)
    ck.ok("b", "q", False, "why", known_gap="#35")
    ck.not_verified("c", "q", "reason")
    assert [i.status for i in ck.items] == [PASS, FAIL, NOT_VERIFIED]
    assert ck.items[1].known_gap == "#35" and ck.items[0].key == "T-1.a"


def test_headline_counts_not_verified_separately_and_never_as_pass():
    cases = {
        "A": make_case("single", {"x": [PASS], "y": [NOT_VERIFIED]}),
        "B": make_case("single", {"x": [PASS], "y": [FAIL]}),
        "E": make_case("e2e", {"x": [PASS, PASS, FAIL], "y": [PASS, PASS, PASS]}),
    }
    h = headline(cases)
    assert h["single"]["checks_passed"] == 2 and h["single"]["checks_not_verified"] == 1
    assert h["single"]["passed_over_verifiable"] == "2/3"
    assert h["single"]["cases_fully_passed"] == "0/2"  # A 有 not_verified，不算全過
    assert h["e2e"]["checks_passed"] == 1 and h["e2e"]["checks_failed"] == 1
    assert h["e2e"]["run_level_pass_rate"] == pytest.approx(5 / 6)
    assert h["e2e_mean_latency_s"] == pytest.approx(15.0)


def test_taipei_to_utc_subtracts_8_hours_across_midnight():
    assert _taipei_to_utc("2026-12-26", "13:15") == "20261226T051500Z"
    assert _taipei_to_utc("2026-12-26", "07:30") == "20261225T233000Z"


def test_find_key_searches_nested_structures():
    assert find_key({"a": [{"k": 1}, {"b": {"k": 2}}]}, "k") == [1, 2]


def test_llm_probe_blocks_and_restores(monkeypatch):
    original = ChatGoogleGenerativeAI._generate
    probe = LLMProbe(block=True)
    with probe.active():
        with pytest.raises(RuntimeError):
            ChatGoogleGenerativeAI._generate(None)
    assert probe.attempts == 1
    assert ChatGoogleGenerativeAI._generate is original
