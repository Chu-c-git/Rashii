from app.agents.graph import graph


def test_graph_runs_with_mock_nodes():
    result = graph.invoke({"photos": [], "address": None, "revision_count": 0})
    assert result["features"] is not None


# TODO(練習 2)：串好 Critic 迴圈後，補兩個測試
#   - Critic 一直退回時，revision_count 最多到 MAX_REVISIONS 就停止（不會無限迴圈）
#   - Critic 回 redo_market 時，下一個執行的是 market 而不是 spatial
#     提示：graph.stream(..., stream_mode="updates") 可以拿到節點執行順序
