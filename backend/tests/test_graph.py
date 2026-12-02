from app.agents import graph as graph_module
from app.agents.critic.node import MAX_REVISIONS
from app.agents.graph import graph

INITIAL = {"photos": [], "address": None, "revision_count": 0}


def _node_order(g) -> list[str]:
    """用 stream_mode="updates" 取得節點執行順序。"""
    return [name for chunk in g.stream(INITIAL, stream_mode="updates") for name in chunk]


def test_graph_runs_with_mock_nodes():
    result = graph.invoke(INITIAL)
    assert result["features"] is not None
    assert result["estimate"] is not None
    assert result["critic_verdict"] == "approve"


def test_rule_critic_rejects_once_then_approves():
    assert _node_order(graph) == ["spatial", "market", "critic", "market", "critic"]
    result = graph.invoke(INITIAL)
    assert result["revision_count"] == 1
    assert len(result["critic_history"]) == 2


def test_critic_loop_stops_at_max_revisions(monkeypatch):
    """Critic 一直退回時，revision_count 最多到 MAX_REVISIONS 就停止（不會無限迴圈）。"""

    def always_reject(state):
        return {
            "critic_verdict": "redo_market",
            "critic_notes": ["永遠退回"],
            "revision_count": state.get("revision_count", 0) + 1,
        }

    monkeypatch.setattr(graph_module, "critic_node", always_reject)
    g = graph_module.build_graph()

    result = g.invoke(INITIAL, {"recursion_limit": 20})
    assert result["revision_count"] == MAX_REVISIONS
    assert _node_order(g).count("critic") == MAX_REVISIONS


def test_redo_market_goes_to_market_not_spatial():
    order = _node_order(graph)
    first_critic = order.index("critic")
    assert order[first_critic + 1] == "market"
    assert order.count("spatial") == 1


def test_redo_features_goes_to_spatial(monkeypatch):
    calls = {"n": 0}

    def reject_features_once(state):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"critic_verdict": "redo_features", "revision_count": 1}
        return {"critic_verdict": "approve"}

    monkeypatch.setattr(graph_module, "critic_node", reject_features_once)
    g = graph_module.build_graph()
    assert _node_order(g) == ["spatial", "market", "critic", "spatial", "market", "critic"]
