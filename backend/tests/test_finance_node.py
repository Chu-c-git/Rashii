"""finance_node 骨架的端到端測試（確定性，不呼叫 LLM、不需要 API key）。

預期值皆依規格書的費率手算；金額單位：元/月。
"""

import pytest

from app.agents.finance.node import finance_node
from app.tools import commute
from app.tools.maps import MapsError

TENANT = {"student_category": "general", "is_taipei_registered": True, "occupants": 1}
MONTH_7 = {"month": 7}  # 夏月


def _run(listings: list[dict], tenant: dict | None = None, assumptions: dict | None = None) -> dict:
    state: dict = {"listings": listings, "tenant": TENANT if tenant is None else tenant}
    state["assumptions"] = MONTH_7 if assumptions is None else assumptions
    return finance_node(state)


def _by_id(output: dict, listing_id: str) -> dict:
    return next(r for r in output["finance_results"] if r["listing_id"] == listing_id)


def _fields(entries: list[dict], listing_id: str | None = None) -> set[str]:
    return {e["field"] for e in entries if listing_id is None or e.get("listing_id") == listing_id}


LISTING_A = {
    "listing_id": "A",
    "name": "A 物件",
    "city": "台北市",
    "rent_monthly": 15000.0,
    "mgmt_fee_monthly": 500.0,
    "fee_electricity": True,
    "monthly_kwh": 400.0,
    "fee_water": True,
    "water_bimonthly_cubic_meters": 20.0,
    "fee_gas": True,
    "gas_mode": "bill_share",
    "gas_bimonthly_cubic_meters": 10.0,
    "gas_share_count": 1,
    "is_self_reported_rooftop": False,
    "deposit_amount": 30000.0,
    "lease_months": 12,
    "commute_monthly_cost": 300.0,
}
LISTING_B = {
    "listing_id": "B",
    "name": "B 物件",
    "city": "新北市",
    "rent_monthly": 12000.0,
    "mgmt_fee_monthly": 0.0,
}


def test_fully_specified_listing_is_computed_by_tools() -> None:
    result = _by_id(_run([LISTING_A]), "A")
    assert result["electricity_monthly"] == 1015.1
    assert result["water_monthly"] == 118.0
    assert result["gas_monthly"] == 117.6
    assert result["subsidy_monthly"] == 4600.0  # 一般 3600 + 設籍臺北市 1000
    assert result["gross_monthly_cost"] == 16750.7
    assert result["included_deposits_monthly_cost"] == 19250.7
    assert result["net_monthly_cost"] == 12150.7
    assert result["ranking_cost"] == 12150.7
    assert result["commute_monthly_cost"] is None
    assert result["rankable"] is True
    assert result["assumptions"] == []
    assert result["data_quality"] == "complete"


def test_missing_fields_are_estimated_and_flagged() -> None:
    output = _run([LISTING_B])
    result = _by_id(output, "B")
    assert result["electricity_monthly"] == 178.0  # 假設 100 度、夏月
    assert result["water_monthly"] == 118.0  # 1 人預設每月 10 度
    assert result["gas_monthly"] == 200.0  # 選項 B 預設固定月費
    assert result["subsidy_monthly"] == 0.0  # 頂樓加蓋資訊缺漏 → 保守為 0.0
    assert result["net_monthly_cost"] == 12496.0
    assert result["ranking_cost"] == 12496.0
    assert result["included_deposits_monthly_cost"] is None
    assert result["data_quality"] == "estimated"
    flagged = _fields(result["assumptions"])
    assert {"monthly_kwh", "gas_mode", "gas_monthly_cost", "water_monthly_cost"} <= flagged
    assert "commute_monthly_cost" not in flagged
    statuses = {e["field"]: e["status"] for e in result["assumptions"]}
    assert statuses["monthly_kwh"] == "assumed"
    assert any(m.startswith("subsidy.") for m in result["missing_info"])


def test_questions_for_landlord_and_tenant() -> None:
    output = _run([LISTING_B])
    landlord = _fields(output["finance_questions_for_landlord"], "B")
    assert {
        "fee_electricity",
        "fee_water",
        "fee_gas",
        "water_pricing",
        "gas_pricing",
        "is_self_reported_rooftop",
        "deposit",
    } <= landlord
    assert all(q["question"] for q in output["finance_questions_for_landlord"])
    tenant = _fields(output["finance_questions_for_tenant"])
    assert "monthly_kwh" in tenant
    assert "student_category" not in tenant  # 使用者已提供


def test_tenant_questions_are_deduplicated_across_listings() -> None:
    second = {**LISTING_B, "listing_id": "B2"}
    output = _run([LISTING_B, second], tenant={})
    fields = [q["field"] for q in output["finance_questions_for_tenant"]]
    assert len(fields) == len(set(fields))
    assert {"student_category", "is_taipei_registered", "monthly_kwh", "occupants"} <= set(fields)


def test_ranking_sorted_by_ranking_cost_ascending() -> None:
    output = _run([LISTING_A, LISTING_B])
    ranking = output["finance_ranking"]
    assert [r["listing_id"] for r in ranking] == ["A", "B"]
    assert [r["rank"] for r in ranking] == [1, 2]
    assert ranking[0]["ranking_cost"] == 12150.7
    assert ranking[1]["data_quality"] == "estimated"


def test_listing_missing_required_field_is_unranked_with_question() -> None:
    listing_c = {
        "listing_id": "C",
        "city": "台北市",
        "mgmt_fee_monthly": 0.0,
        "fee_electricity": False,
        "fee_water": False,
        "fee_gas": False,
        "is_self_reported_rooftop": False,
    }
    output = _run([LISTING_B, listing_c])
    result = _by_id(output, "C")
    assert result["rankable"] is False
    assert result["net_monthly_cost"] is None
    assert result["ranking_cost"] is None
    assert result["data_quality"] == "incomplete"
    assert "cost.rent_monthly" in result["missing_info"]
    assert [r["listing_id"] for r in output["finance_ranking"]] == ["B"]
    assert [u["listing_id"] for u in output["finance_unranked"]] == ["C"]
    assert "rent_monthly" in _fields(output["finance_questions_for_landlord"], "C")


def test_included_fees_are_zero_and_not_asked_or_assumed() -> None:
    listing_d = {
        "listing_id": "D",
        "city": "台北市",
        "rent_monthly": 10000.0,
        "mgmt_fee_monthly": 300.0,
        "fee_electricity": False,
        "fee_water": False,
        "fee_gas": False,
        "is_self_reported_rooftop": False,
        "commute_monthly_cost": 0.0,
    }
    output = _run([listing_d])
    result = _by_id(output, "D")
    assert (result["electricity_monthly"], result["water_monthly"], result["gas_monthly"]) == (
        0.0,
        0.0,
        0.0,
    )
    assert result["gross_monthly_cost"] == 10300.0
    assert result["subsidy_monthly"] == 4600.0  # min(月租 10000, 上限 4600)
    assert result["net_monthly_cost"] == 5700.0
    assert result["assumptions"] == []
    assert "monthly_kwh" not in _fields(output["finance_questions_for_tenant"])


def test_gas_bill_share_with_missing_usage_falls_back_to_fixed_and_asks() -> None:
    listing_e = {
        "listing_id": "E",
        "city": "台北市",
        "rent_monthly": 10000.0,
        "mgmt_fee_monthly": 0.0,
        "fee_electricity": False,
        "fee_water": False,
        "fee_gas": True,
        "gas_mode": "bill_share",
        "gas_share_count": 2,
        "is_self_reported_rooftop": False,
    }
    output = _run([listing_e])
    result = _by_id(output, "E")
    assert result["gas_monthly"] == 200.0
    assert result["net_monthly_cost"] == 5600.0  # 10200 − 4600
    assert "gas.bimonthly_cubic_meters" in result["missing_info"]
    assert "gas_mode" in _fields(result["assumptions"])
    assert "gas_pricing" in _fields(output["finance_questions_for_landlord"], "E")


def test_gas_included_adds_water_heater_kwh_into_electricity() -> None:
    listing_g = {
        "listing_id": "G",
        "city": "新北市",
        "rent_monthly": 10000.0,
        "mgmt_fee_monthly": 0.0,
        "fee_electricity": True,
        "monthly_kwh": 100.0,
        "fee_water": False,
        "fee_gas": False,  # 瓦斯已內含 → 輸出電熱水器加計度數
        "water_heater_monthly_kwh": 300.0,
        "is_self_reported_rooftop": False,
    }
    result = _by_id(_run([listing_g]), "G")
    assert result["gas_monthly"] == 0.0
    assert result["electricity_monthly"] == 1015.1  # (100 + 300) 度，夏月
    assert result["subsidy_monthly"] == 3600.0  # 非臺北市無加碼
    assert result["net_monthly_cost"] == 7415.1


def test_landlord_rate_is_used_when_provided() -> None:
    listing_h = {
        "listing_id": "H",
        "city": "新北市",
        "rent_monthly": 10000.0,
        "mgmt_fee_monthly": 0.0,
        "fee_electricity": True,
        "monthly_kwh": 400.0,
        "landlord_rate_per_kwh": 4.0,
        "fee_water": False,
        "fee_gas": False,
        "water_heater_monthly_kwh": 0.0,
        "is_self_reported_rooftop": False,
    }
    result = _by_id(_run([listing_h]), "H")
    assert result["electricity_monthly"] == 1600.0
    assert result["electricity_diff_vs_taipower"] == 584.9
    assert result["net_monthly_cost"] == 8000.0


def test_month_is_flagged_when_not_provided() -> None:
    result = _by_id(_run([LISTING_A], assumptions={}), "A")
    assert "month" in _fields(result["assumptions"])
    assert result["electricity_monthly"] == 1015.1  # 預設以夏月估算
    assert result["data_quality"] == "estimated"


def test_tool_value_error_marks_listing_unrankable_without_crashing_others() -> None:
    bad = {**LISTING_A, "listing_id": "F", "gas_lamp_type": "C"}
    output = _run([bad, LISTING_B])
    result = _by_id(output, "F")
    assert result["rankable"] is False
    assert result["errors"]
    assert [r["listing_id"] for r in output["finance_ranking"]] == ["B"]


def test_duplicate_listing_ids_raise() -> None:
    with pytest.raises(ValueError):
        _run([LISTING_B, LISTING_B])


def test_missing_listing_id_gets_generated() -> None:
    listing = {k: v for k, v in LISTING_B.items() if k != "listing_id"}
    output = _run([listing])
    assert output["finance_results"][0]["listing_id"] == "listing-1"


def test_empty_listings() -> None:
    output = finance_node({})
    assert output["finance_results"] == []
    assert output["finance_ranking"] == []
    assert output["monthly_cost"] is None
    assert output["finance_sensitivity"]["stable"] is True


def test_single_listing_input_uses_normalized_and_aligned_output() -> None:
    output = finance_node(
        {
            "listing": {
                "listing_id": "single",
                "rent_monthly": 10000.0,
                "mgmt_fee_monthly": 0.0,
                "fee_electricity": False,
                "fee_water": False,
                "fee_gas": False,
                "is_self_reported_rooftop": False,
            },
            "tenant": {},
            "assumptions": {},
        }
    )
    assert len(output["finance_results"]) == 1
    assert output["finance_results"][0]["listing_id"] == "single"
    assert output["monthly_cost"]["rent_ntd"] == 10000.0
    assert output["monthly_cost"]["net_total_ntd"] == 10000.0
    assert output["monthly_cost"]["commute_ntd"] is None


def test_placeholder_note_is_present() -> None:
    output = _run([LISTING_B])
    assert not any("通勤成本" in n for n in output["finance_notes"])
    assert output["finance_results"][0]["commute_monthly_cost"] is None


# ---- 敏感度分析 ----
def _sens_listing(listing_id: str, rent: float, electricity_extra: bool) -> dict:
    return {
        "listing_id": listing_id,
        "city": "新北市",
        "rent_monthly": rent,
        "mgmt_fee_monthly": 0.0,
        "fee_electricity": electricity_extra,
        "monthly_kwh": 400.0,
        "fee_water": False,
        "fee_gas": False,
        "water_heater_monthly_kwh": 0.0,
        "is_self_reported_rooftop": False,
    }


def test_sensitivity_detects_rank_flip_and_critical_factor() -> None:
    # X 租金較低但電費另計；Y 租金較高但含電費。
    # 基準（夏月 400 度）：X = 10000 + 1015.1 = 11015.1 > Y = 11000.0
    x = _sens_listing("X", 10000.0, True)
    y = _sens_listing("Y", 11000.0, False)
    output = _run([x, y], tenant={})
    sens = output["finance_sensitivity"]
    assert sens["base_ranking"] == ["Y", "X"]
    assert sens["top_gap"] == 15.1
    assert sens["stable"] is False
    assert sens["top1_stable"] is False
    by_name = {s["name"]: s for s in sens["scenarios"]}
    assert by_name["kwh_low"]["ranking"] == ["X", "Y"]  # 280 度 → X = 10621.6
    assert by_name["non_summer"]["ranking"] == ["X", "Y"]  # 非夏月 X = 10907.3
    assert by_name["kwh_high"]["ranking"] == ["Y", "X"]
    assert by_name["no_subsidy"]["ranking"] == ["Y", "X"]
    assert by_name["kwh_low"]["displacement"] == 2
    assert by_name["kwh_low"]["top1_changed"] is True
    assert by_name["kwh_high"]["top1_changed"] is False
    assert sens["most_critical_factor"] == "kwh_low"


def test_sensitivity_single_listing_is_stable() -> None:
    sens = _run([LISTING_A])["finance_sensitivity"]
    assert sens["base_ranking"] == ["A"]
    assert sens["stable"] is True
    assert sens["top_gap"] is None
    assert sens["most_critical_factor"] is None


# ---- 通勤地址轉座標（#20 FI2）----
class FakeMaps:
    def __init__(self, point=(25.0, 121.6), error: Exception | None = None):
        self.point, self.error, self.calls = point, error, []

    def geocode(self, address):
        self.calls.append(address)
        if self.error:
            raise self.error
        return self.point


@pytest.fixture
def offline_commute(monkeypatch):
    """通勤時間不打 Google Routes：沒有金鑰就走估算備援。"""
    monkeypatch.setattr(commute, "_default_api_key", lambda: "")


def _commute_state(tenant: dict, **extra) -> dict:
    listing = {**LISTING_B, "lat": 24.98, "lng": 121.57}
    del listing["listing_id"]
    return {"listing": listing, "tenant": tenant, "assumptions": MONTH_7, **extra}


def test_commute_address_is_geocoded_into_minutes(offline_commute) -> None:
    maps = FakeMaps()
    state = _commute_state({"commute_address": "政大"})
    before = {"listing": dict(state["listing"]), "tenant": dict(state["tenant"])}
    output = finance_node(state, maps=maps)
    minutes = output["finance_results"][0]["commute_one_way_minutes"]
    assert isinstance(minutes, int) and minutes > 0
    assert maps.calls == ["政大"]
    assert output["monthly_cost"]["commute_ntd"] is None  # 通勤只算時間，不計入成本（PR #32）
    assert state["tenant"] == before["tenant"]  # 不改動傳入的 state
    assert state["listing"] == before["listing"]


def test_commute_address_from_user_profile(offline_commute) -> None:
    state = _commute_state({}, user_profile={"commute_address": "政大"})
    del state["tenant"]
    output = finance_node(state, maps=FakeMaps())
    assert isinstance(output["finance_results"][0]["commute_one_way_minutes"], int)


@pytest.mark.parametrize(
    "maps", [FakeMaps(error=MapsError("boom")), FakeMaps(point=None)], ids=["error", "not_found"]
)
def test_commute_geocode_failure_adds_note_without_raising(maps, offline_commute) -> None:
    output = finance_node(_commute_state({"commute_address": "不存在的地址"}), maps=maps)
    assert output["finance_results"][0]["commute_one_way_minutes"] is None
    assert any("不存在的地址" in n for n in output["finance_notes"])
    assert output["monthly_cost"]["rent_ntd"] == 12000.0


def test_explicit_commute_destination_wins(offline_commute) -> None:
    maps = FakeMaps()
    tenant = {"commute_address": "政大", "commute_destination": (25.04, 121.51)}
    output = finance_node(_commute_state(tenant), maps=maps)
    assert maps.calls == []
    assert isinstance(output["finance_results"][0]["commute_one_way_minutes"], int)


def test_studio_finance_graph_keeps_inputs_and_outputs() -> None:
    """FI3：Studio 用的 finance_graph 有自己的 State，不能丟掉 listings／tenant／assumptions。"""
    import json
    from pathlib import Path

    from app.agents.dev_graphs import finance_graph

    path = Path(__file__).parent.parent / "studio_inputs/5_finance/normal_two_listings_student.json"
    state = json.loads(path.read_text(encoding="utf-8"))["input"]
    output = finance_graph.invoke(state)
    assert output["finance_ranking"]
    assert output["finance_results"]
