from app.agents import graph as graph_module
from app.agents.critic.node import MAX_REVISIONS
from app.agents.graph import graph
from app.agents.market.node import market_node as mock_market_node
from app.agents.state import FieldEvidence, PropertyFeatures

INITIAL = {"photos": [], "address": None, "revision_count": 0}


def _node_order(g) -> list[str]:
    """用 stream_mode="updates" 取得節點執行順序。"""
    return [name for chunk in g.stream(INITIAL, stream_mode="updates") for name in chunk]


def _critic_sequence(verdicts: list[str]):
    """依序回傳指定判定的假 Critic，用來測試路由。"""
    calls = {"n": 0}

    def fake_critic(state):
        verdict = verdicts[min(calls["n"], len(verdicts) - 1)]
        calls["n"] += 1
        update = {"critic_verdict": verdict}
        if verdict.startswith("redo"):
            update["revision_count"] = state.get("revision_count", 0) + 1
        return update

    return fake_critic


def test_graph_runs_with_mock_nodes(monkeypatch):
    # 空間鑑識已改接 Gemini，這裡用固定特徵代替，不呼叫 LLM
    features = PropertyFeatures(
        building_type=FieldEvidence(value="公寓", confidence=0.8),
        renovation_level=FieldEvidence(value="一般", confidence=0.8),
    )
    monkeypatch.setattr(graph_module, "spatial_node", lambda state: {"features": features})
    g = graph_module.build_graph(market=mock_market_node)

    result = g.invoke(INITIAL)
    assert result["features"] is not None
    assert result["estimate"] is not None
    # mock 資料符合所有規則 → 一輪就放行
    assert result["critic_verdict"] == "approve"
    assert _node_order(g) == ["spatial", "market", "critic"]


def test_no_photos_escalates():
    """沒有照片時特徵全空，重看也不會改善 → 交給使用者判斷，不會放行。"""
    assert graph.invoke(INITIAL)["critic_verdict"] == "escalate"


def test_critic_loop_has_safety_limit(monkeypatch):
    """即使 Critic 一直退回，迴圈也會被安全上限擋下（不會無限迴圈）。"""
    monkeypatch.setattr(graph_module, "critic_node", _critic_sequence(["redo_market"]))
    g = graph_module.build_graph()

    result = g.invoke(INITIAL, {"recursion_limit": 30})
    assert result["revision_count"] == MAX_REVISIONS + 1
    assert _node_order(g).count("critic") == MAX_REVISIONS + 1


def test_redo_market_goes_to_market_not_spatial(monkeypatch):
    monkeypatch.setattr(graph_module, "critic_node", _critic_sequence(["redo_market", "approve"]))
    g = graph_module.build_graph()
    assert _node_order(g) == ["spatial", "market", "critic", "market", "critic"]


def test_redo_features_goes_to_spatial(monkeypatch):
    monkeypatch.setattr(graph_module, "critic_node", _critic_sequence(["redo_features", "approve"]))
    g = graph_module.build_graph()
    assert _node_order(g) == ["spatial", "market", "critic", "spatial", "market", "critic"]


def test_escalate_ends_the_graph(monkeypatch):
    monkeypatch.setattr(graph_module, "critic_node", _critic_sequence(["escalate"]))
    g = graph_module.build_graph()
    assert _node_order(g) == ["spatial", "market", "critic"]
