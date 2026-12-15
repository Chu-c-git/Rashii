"""2_market 市場分析 8 節點子圖的整合測試（正常首次執行、放寬與樣本不足、Critic 退回）。"""

from datetime import date

from mcp import Client

from app.agents.critic.node import critic_node
from app.agents.market.graph import CriticFeedbackFilters, build_market_graph
from app.agents.market.tool_client import LocalMarketTools, MCPMarketTools
from app.agents.state import CriticIssue, FieldEvidence, Listing, PropertyFeatures
from app.mcp_servers import server as mcp_server
from app.mcp_servers.server import mcp
from tests.test_real_estate import FakeRepo


def _sample_row(idx: int, rent: float = 15500.0, age: float = 15.0) -> dict:
    return {
        "source": "lvr" if idx % 2 == 0 else "rental591",
        "source_id": f"C{idx}",
        "distance_m": 100.0 + idx * 30,
        "room_type": "獨立套房",
        "rent_twd_per_month": rent,
        "area_ping": 10.0,
        "floor": 3,
        "total_floors": 5,
        "building_type": "公寓",
        "building_age_years": age,
        "event_date": "2026-06-01",
    }


def _base_features() -> PropertyFeatures:
    return PropertyFeatures(
        building_type=FieldEvidence(value="公寓", confidence=0.9),
        area_ping=FieldEvidence(value=10.0, confidence=0.85),
        renovation_level=FieldEvidence(value="一般", confidence=0.8),
        housing_floor=FieldEvidence(value=3, confidence=0.8),
        has_elevator=FieldEvidence(value=False, confidence=0.9),
    )


def _node_order(graph, state) -> list[str]:
    return [name for chunk in graph.stream(state, stream_mode="updates") for name in chunk]


# ---------- 情境 1：正常首次執行（零 LLM、通過 Critic） ----------


def test_market_graph_normal_first_run_zero_llm():
    rows = [_sample_row(i, rent=15000 + i * 300) for i in range(5)]
    repo = FakeRepo(
        rows=rows,
        areas={
            "default": {
                "level": "village",
                "month": "2026-10-01",
                "n": 18,
                "median_rent_twd_per_month": 15600.0,
            }
        },
    )

    class FailIfCalledLLM:
        def with_structured_output(self, schema):
            raise AssertionError("首次執行不應呼叫 LLM")

    graph = build_market_graph(tools=LocalMarketTools(repo), llm=FailIfCalledLLM())
    initial = {
        "features": _base_features(),
        "listing": Listing(source="591", source_id="R100", rent_ntd=16000, included_fees=["水"]),
        "location": [24.99, 121.55],
        "data_conflicts": ["租金欄位 16,000 與內文 17,000 不符", "交通便利"],
        "critic_notes": [],
    }
    order = _node_order(graph, initial)
    assert order == [
        "intake",
        "query_comparables",
        "adjust_and_price",
        "analyze_alternatives",
        "respond",
    ]

    result = graph.invoke(initial)
    assert result["insufficient_sample"] is False
    assert len(result["comparables"]) == 5
    assert result["estimate"].low <= result["estimate"].point <= result["estimate"].high
    assert result["estimate"].reasoning.strip() != ""
    assert "5 筆" in result["estimate"].reasoning
    assert len(result["nearby_areas"]) >= 1
    assert any("租金" in log for log in result["query_log"])
    assert any("CV=" in log for log in result["query_log"])
    assert not any("交通便利" in log for log in result["query_log"])

    # 驗證下游 Critic 能直接 approve
    critic_out = critic_node(
        {
            "features": initial["features"],
            "comparables": result["comparables"],
            "estimate": result["estimate"],
            "revision_count": 0,
        }
    )
    assert critic_out["critic_verdict"] == "approve"


# ---------- 情境 2：樣本不足逐圈放寬 & 達上限標記不足 ----------


def test_market_graph_relaxes_h3_rings_until_enough_samples():
    class RingExpandingTools(LocalMarketTools):
        def __init__(self):
            super().__init__(FakeRepo())
            self.rings_seen: list[int] = []

        def query_comparables(self, lat, lng, rings=2, months=12, **kwargs):
            self.rings_seen.append(rings)
            if rings < 4:
                return super().query_comparables(lat, lng, rings=rings, months=months, **kwargs)
            # 第 4 圈找到 5 筆
            repo = FakeRepo(rows=[_sample_row(i) for i in range(5)])
            return LocalMarketTools(repo).query_comparables(
                lat, lng, rings=rings, months=months, **kwargs
            )

    tools = RingExpandingTools()
    # 先在第 2, 3 圈放 2 筆，第 4 圈給 5 筆
    tools._repo = FakeRepo(rows=[_sample_row(0), _sample_row(1)])
    graph = build_market_graph(tools=tools)

    result = graph.invoke(
        {
            "features": _base_features(),
            "location": [24.99, 121.55],
            "critic_notes": [],
        }
    )
    assert tools.rings_seen == [2, 3, 4]
    assert result["insufficient_sample"] is False
    assert any("第 2 圈" in log and "第 3 圈" in log for log in result["query_log"])
    assert any("第 3 圈" in log and "第 4 圈" in log for log in result["query_log"])


def test_market_graph_marks_insufficient_when_exhausted():
    repo = FakeRepo(rows=[_sample_row(0), _sample_row(1)])
    graph = build_market_graph(tools=LocalMarketTools(repo))
    initial = {
        "features": _base_features(),
        "location": [24.99, 121.55],
        "critic_notes": [],
    }
    order = _node_order(graph, initial)
    assert "relax_criteria" in order
    assert "mark_insufficient" in order
    assert "adjust_and_price" not in order

    result = graph.invoke(initial)
    assert result["insufficient_sample"] is True
    assert result["estimate"].insufficient_sample is True
    assert any("標記樣本不足" in log for log in result["query_log"])
    # Critic 應直接 escalate，不退回重算
    assert critic_node({"estimate": result["estimate"], "revision_count": 0})["critic_verdict"] == (
        "escalate"
    )


def test_market_graph_handles_missing_location_gracefully():
    graph = build_market_graph(tools=LocalMarketTools(FakeRepo()))
    result = graph.invoke({"features": _base_features(), "critic_notes": []})
    assert result["insufficient_sample"] is True
    assert result["estimate"].insufficient_sample is True
    assert any("座標" in log for log in result["query_log"])


# ---------- 情境 3：Critic 退回重算（呼叫 LLM 解析回饋） ----------


def test_market_graph_parses_critic_feedback_and_filters():
    rows = [_sample_row(i, age=15.0 + i * 2) for i in range(5)]
    rows.append(_sample_row(99, age=15.0))
    rows[-1]["source"] = "lvr"
    rows[-1]["source_id"] = "BAD"
    rows.append(_sample_row(100, age=40.0))
    rows[-1]["source"] = "lvr"
    rows[-1]["source_id"] = "OLD"
    repo = FakeRepo(rows=rows)

    class FakeStructuredLLM:
        def __init__(self):
            self.called = 0

        def with_structured_output(self, schema):
            outer = self

            class Runner:
                def invoke(self, messages):
                    outer.called += 1
                    return CriticFeedbackFilters(exclude_ids=["lvr:BAD"], max_age_diff=15)

            return Runner()

    llm = FakeStructuredLLM()
    graph = build_market_graph(tools=LocalMarketTools(repo), llm=llm)
    initial = {
        "features": _base_features(),
        "listing": {"source_id": "R1", "age_years": 15.0, "included_fees": []},
        "location": [24.99, 121.55],
        "critic_notes": ["請排除案例 lvr:BAD，且屋齡差距不超過 15 年"],
    }
    order = _node_order(graph, initial)
    assert order[0:2] == ["intake", "parse_feedback"]

    llm.called = 0
    result = graph.invoke(initial)
    assert llm.called == 1
    ids = [c.id for c in result["comparables"]]
    assert "lvr:BAD" not in ids
    assert "lvr:OLD" not in ids
    assert len(ids) == 5
    assert any("Critic 回饋" in log for log in result["query_log"])


def test_market_graph_parses_structured_critic_notes_without_llm():
    rows = [_sample_row(i) for i in range(6)]
    rows[-1]["source"] = "lvr"
    rows[-1]["source_id"] = "BAD"
    repo = FakeRepo(rows=rows)

    class FailIfCalledLLM:
        def with_structured_output(self, schema):
            raise AssertionError("結構化 critic_notes 不應呼叫 LLM")

    graph = build_market_graph(tools=LocalMarketTools(repo), llm=FailIfCalledLLM())
    result = graph.invoke(
        {
            "features": _base_features(),
            "location": [24.99, 121.55],
            "critic_notes": ['{"exclude_ids": ["lvr:BAD"], "force_relax": true}'],
        }
    )
    assert "lvr:BAD" not in [c.id for c in result["comparables"]]
    assert len(result["comparables"]) == 5


# ---------- MCP 整合驗證 ----------


def test_market_graph_runs_through_mcp_server(monkeypatch):
    fake_repo = FakeRepo(rows=[_sample_row(i) for i in range(5)])
    monkeypatch.setattr(mcp_server, "get_rental_repository", lambda: fake_repo)

    # 確認 Client(mcp) 可連線並在子圖內正常執行
    assert Client is not None
    graph = build_market_graph(tools=MCPMarketTools(mcp))
    result = graph.invoke(
        {
            "features": _base_features(),
            "location": [24.99, 121.55],
            "critic_notes": [],
        }
    )
    assert result["insufficient_sample"] is False
    assert len(result["comparables"]) == 5
    assert isinstance(result["comparables"][0].deal_date, date)


def test_market_graph_stops_without_relax_when_mcp_unreachable(monkeypatch):
    class BrokenClient:
        calls = 0

        def __init__(self, target):
            pass

        async def __aenter__(self):
            BrokenClient.calls += 1
            raise ConnectionError("connection refused")

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("mcp.Client", BrokenClient)

    graph = build_market_graph(tools=MCPMarketTools("http://127.0.0.1:1/mcp"))
    initial = {
        "features": _base_features(),
        "location": [24.99, 121.55],
        "critic_notes": [],
    }
    order = _node_order(graph, initial)
    assert BrokenClient.calls == 1
    assert order == ["intake", "query_comparables", "mark_insufficient", "respond"]

    result = graph.invoke(initial)
    assert result["insufficient_sample"] is True
    assert result["estimate"].insufficient_sample is True
    assert "工具失敗" in result["estimate"].reasoning
    assert any("工具失敗" in log for log in result["query_log"])
    assert not any("放寬至上限" in log for log in result["query_log"])


def test_market_graph_falls_back_to_listing_area_and_floor_when_missing_or_low_conf():
    # 比較案例皆為 10 坪、3 樓，目標物件為 6 坪、5 樓（features 坪數缺失、樓層低信心）
    rows = [_sample_row(i, rent=15000.0) for i in range(5)]
    for row in rows:
        row["room_type"] = "分租套房"
        row["area_ping"] = 10.0
        row["floor"] = 3
    repo = FakeRepo(rows=rows)

    features = PropertyFeatures(
        building_type=FieldEvidence(value="公寓", confidence=0.9),
        area_ping=FieldEvidence(value=None, confidence=0.0),
        renovation_level=FieldEvidence(value="一般", confidence=0.8),
        housing_floor=FieldEvidence(value=1, confidence=0.2),
        has_elevator=FieldEvidence(value=False, confidence=0.9),
    )
    listing = Listing(
        source="591",
        source_id="R200",
        rent_ntd=10000,
        area_ping=6.0,
        floor=5,
        included_fees=[],
    )

    graph = build_market_graph(tools=LocalMarketTools(repo))
    result = graph.invoke(
        {
            "features": features,
            "listing": listing,
            "location": [24.99, 121.55],
            "critic_notes": [],
        }
    )
    assert result["insufficient_sample"] is False
    # 6.0 坪 < 15 坪會推論為套房（這裡測試集房型為分租套房，若放寬不限房型仍可取得）
    # 確定性調整應依 6.0 坪（與案例 10 坪差 4 坪）而非空值不調整
    assert result["estimate"].point < 15000
    assert any("area_ping" in log and "6.0" in log for log in result["query_log"])
    assert any("housing_floor" in log and "5" in log for log in result["query_log"])
    assert "area_ping" not in result["estimate"].cited_features
    assert "housing_floor" not in result["estimate"].cited_features


def test_market_graph_tightens_on_high_dispersion_without_llm():
    from app.tools.real_estate import compute_rent_cv

    # 5 筆正常套房 + 1 筆極端離群租金套房（同一房型）
    rows = [_sample_row(i, rent=15000 + i * 200) for i in range(5)]
    rows.append(_sample_row(99, rent=48000))
    repo = FakeRepo(rows=rows)

    class FailIfCalledLLM:
        def with_structured_output(self, schema):
            raise AssertionError("結構化 critic_feedback 不應呼叫 LLM")

    graph = build_market_graph(tools=LocalMarketTools(repo), llm=FailIfCalledLLM())

    first_round = graph.invoke(
        {
            "features": _base_features(),
            "listing": Listing(source="591", source_id="R300", room_type="獨立套房"),
            "location": [24.99, 121.55],
            "critic_notes": [],
        }
    )
    first_cv = compute_rent_cv([c.adjusted_rent for c in first_round["comparables"]])

    second_round = graph.invoke(
        {
            "features": _base_features(),
            "listing": Listing(source="591", source_id="R300", room_type="獨立套房"),
            "location": [24.99, 121.55],
            "critic_feedback": [
                CriticIssue(
                    target="market",
                    code="high_dispersion",
                    message="比較案例租金離散度過高",
                )
            ],
            "critic_notes": ["比較案例租金離散度過高"],
        }
    )
    second_cv = compute_rent_cv([c.adjusted_rent for c in second_round["comparables"]])
    assert second_cv is not None and first_cv is not None and second_cv < first_cv
    assert len(second_round["comparables"]) == 5
    assert not any("放寬為不限相似房型" in log for log in second_round["query_log"])
    assert any("IQR" in log for log in second_round["query_log"])
