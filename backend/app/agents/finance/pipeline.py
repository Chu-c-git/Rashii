"""財務精算 Agent 的確定性管線（無 LLM、無外部呼叫，只呼叫 tools/ 的純函數）。

預期流程（每個物件）：瓦斯 → 電費（併入電熱水器加計度數）→ 水費 → 學生補貼 → 單月總成本
→ 通勤時間與成本 → 排序成本。缺漏時：能推估就用「假設值」並標記，
不能推估就產生問房東／問使用者的問題；所有數字都由 tools/ 計算，這裡不做金額運算。

TODO(LLM)：問題清單目前是固定模板；之後可交給 LLM 依對話脈絡改寫語氣與合併問題（仍不得算數字）。
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from app.tools.commute import (
    CommuteFetcher,
    CommuteResult,
    LatLng,
    TravelMode,
    get_commute_time,
    monthly_commute_cost,
    monthly_commute_minutes,
)
from app.tools.electricity import compare_electricity
from app.tools.gas import calculate_monthly_gas
from app.tools.ranking import rank_by_cost, rank_displacement, ranking_cost, scale_value, top_gap
from app.tools.subsidy import calculate_student_subsidy
from app.tools.total_cost import calculate_total_monthly_cost
from app.tools.water import estimate_monthly_water

SUMMER_FALLBACK_MONTH = 7  # 未提供月份時，保守以夏月電價估算


# ---------------------------------------------------------------- 輸入／假設
@dataclass
class ListingInput:
    """單一物件的輸入（欄位皆可缺漏；金額單位元/月，度數單位度）。"""

    listing_id: str
    name: str | None = None
    city: str | None = None
    lat: float | None = None
    lng: float | None = None
    commute_origin: LatLng | None = None
    commute_destination: LatLng | None = None
    commute_mode: TravelMode | None = None
    rent_monthly: float | None = None
    mgmt_fee_monthly: float | None = None
    # fee_* ：True = 租金未包含（需額外計算）；False = 已內含（額外費用 0.0）；None = 未標示
    fee_electricity: bool | None = None
    fee_water: bool | None = None
    fee_gas: bool | None = None
    monthly_kwh: float | None = None
    landlord_rate_per_kwh: float | None = None
    water_fixed_monthly_fee: float | None = None
    water_bimonthly_cubic_meters: float | None = None
    gas_mode: str | None = None
    gas_custom_monthly_fee: float | None = None
    gas_bimonthly_cubic_meters: float | None = None
    gas_share_count: int | None = None
    gas_lamp_type: str = "A"
    water_heater_monthly_kwh: float | None = None
    other_monthly_fees: float | None = None
    deposit_amount: float | None = None
    lease_months: int | None = None
    is_self_reported_rooftop: bool | None = None
    commute_monthly_cost: float | None = None


@dataclass
class TenantProfile:
    """使用者（房客）資料，所有物件共用。"""

    student_category: str | None = None
    is_taipei_registered: bool | None = None
    occupants: int | None = None  # 共用水表的同住人數
    commute_destination: LatLng | None = None
    commute_mode: TravelMode | None = None


@dataclass(frozen=True)
class FinanceAssumptions:
    """資料缺漏時使用的假設值。"""

    month: int | None = None  # None → 使用 SUMMER_FALLBACK_MONTH 並標記
    default_monthly_kwh: float = 100.0  # 假設：每月用電度數
    default_occupants: int = 1  # 假設：共用水表人數
    water_heater_monthly_kwh: float = 0.0  # 假設：瓦斯內含時電熱水器加計度數
    commute_days_per_month: int = 22  # 假設：每月通勤天數
    commute_cost_per_minute: float = 0.0  # 佔位：每分鐘通勤成本單價（元/分鐘）
    commute_round_trip: bool = True  # 假設：每日通勤是否來回計算
    default_commute_mode: TravelMode = "transit"  # 假設：預設通勤方式
    placeholder_commute_monthly_cost: float = 0.0  # 佔位：無座標／無既有成本時的預設金額


@dataclass(frozen=True)
class Scenario:
    """敏感度分析情境。"""

    name: str
    label: str
    kwh_factor: float = 1.0
    month_override: int | None = None
    disable_subsidy: bool = False


BASELINE = Scenario("baseline", "基準情境")
SENSITIVITY_SCENARIOS: tuple[Scenario, ...] = (
    Scenario("kwh_low", "用電量 −30%", kwh_factor=0.7),
    Scenario("kwh_high", "用電量 +50%", kwh_factor=1.5),
    Scenario("non_summer", "改用非夏月電價", month_override=1),
    Scenario("no_subsidy", "不計入學生補貼", disable_subsidy=True),
)

# 問題模板：field -> (對象, 問題)
QUESTIONS: dict[str, tuple[str, str]] = {
    "rent_monthly": ("landlord", "請問每月租金是多少？"),
    "mgmt_fee_monthly": ("landlord", "請問每月管理費是多少？沒有的話請回覆 0。"),
    "fee_electricity": (
        "landlord",
        "請問電費是否已包含在租金內？若另計，是依台電帳單還是每度多少元？",
    ),
    "landlord_rate": ("landlord", "電費另計的話，每度電怎麼計算？"),
    "fee_water": ("landlord", "請問水費是否已包含在租金內？"),
    "water_pricing": ("landlord", "水費若另計，是固定月費還是依度數／人數分攤？每月約多少？"),
    "fee_gas": ("landlord", "請問瓦斯費是否已包含在租金內？"),
    "gas_pricing": ("landlord", "瓦斯若另計，是固定月費、自繳還是依帳單平分？每月約多少？"),
    "water_heater_kwh": ("landlord", "熱水器是電熱水器嗎？每月約用幾度電？"),
    "is_self_reported_rooftop": ("landlord", "請問此物件是否為頂樓加蓋？"),
    "city": ("landlord", "請問物件位於哪個縣市？"),
    "commute_origin": ("landlord", "請問物件的精確地址或經緯度座標為何，以便計算通勤時間？"),
    "deposit": ("landlord", "請問押金金額與租約期間（幾個月）？"),
    "monthly_kwh": ("tenant", "你預估每月用電約幾度？"),
    "occupants": ("tenant", "同住（共用水表）共幾人？"),
    "student_category": ("tenant", "你的學生補貼身分是？（一般／社會弱勢／經濟弱勢）"),
    "is_taipei_registered": ("tenant", "你是否設籍臺北市？"),
    "commute_destination": ("tenant", "你平常通勤的目的地（如學校或公司）地址或經緯度座標為何？"),
}


# ---------------------------------------------------------------- 結果
@dataclass
class ListingResult:
    listing_id: str
    name: str | None = None
    electricity_monthly: float | None = None
    electricity_diff_vs_taipower: float | None = None  # 房東自訂單價 − 台電（元/月）
    water_monthly: float | None = None
    gas_monthly: float | None = None
    subsidy_monthly: float | None = None
    subsidy_eligible: bool | None = None
    gross_monthly_cost: float | None = None
    included_deposits_monthly_cost: float | None = None
    amortized_deposit_monthly: float | None = None
    net_monthly_cost: float | None = None
    commute_one_way_minutes: int | None = None
    commute_monthly_minutes: int | None = None
    commute_monthly_cost: float | None = None
    commute_source: str | None = None
    ranking_cost: float | None = None
    rankable: bool = False
    data_quality: str = "incomplete"  # complete / estimated / incomplete
    assumptions: list[dict[str, Any]] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    ask_fields: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _build[T](cls: type[T], data: dict[str, Any]) -> T:
    names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{k: v for k, v in data.items() if k in names})


def _normalize_latlng(value: Any) -> LatLng | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return (float(value[0]), float(value[1]))
    if isinstance(value, dict) and "lat" in value and "lng" in value:
        return (float(value["lat"]), float(value["lng"]))
    return None


def _note(result: ListingResult, field_name: str, value: Any, status: str, reason: str) -> None:
    result.assumptions.append(
        {"field": field_name, "value": value, "status": status, "reason": reason}
    )


def _ask(result: ListingResult, key: str) -> None:
    if key not in result.ask_fields:
        result.ask_fields.append(key)


# ---------------------------------------------------------------- 通勤計算（單物件單次查詢）
def _resolve_commute(
    result: ListingResult,
    listing: ListingInput,
    tenant: TenantProfile,
    assumptions: FinanceAssumptions,
    commute_fn: Callable[..., CommuteResult] = get_commute_time,
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> tuple[int | None, int | None, float, str]:
    """回傳 (one_way_minutes, monthly_minutes, monthly_cost, source)。"""
    days = assumptions.commute_days_per_month
    cost_per_min = assumptions.commute_cost_per_minute
    round_trip = assumptions.commute_round_trip

    if days == 0:
        result.commute_one_way_minutes = 0
        result.commute_monthly_minutes = 0
        _note(result, "commute_days_per_month", 0, "assumed", "每月通勤天數設為 0 天")
        return 0, 0, 0.0, "zero_days"

    if listing.commute_monthly_cost is not None:
        cost = round(float(listing.commute_monthly_cost), 2)
        return None, None, cost, "provided"

    origin = _normalize_latlng(listing.commute_origin)
    if origin is None and listing.lat is not None and listing.lng is not None:
        origin = (float(listing.lat), float(listing.lng))

    destination = _normalize_latlng(listing.commute_destination) or _normalize_latlng(
        tenant.commute_destination
    )

    if origin is None or destination is None:
        if origin is None:
            result.missing_info.append("commute.origin")
            _ask(result, "commute_origin")
        if destination is None:
            result.missing_info.append("commute.destination")
            _ask(result, "commute_destination")
        fallback_cost = assumptions.placeholder_commute_monthly_cost
        _note(
            result,
            "commute_monthly_cost",
            fallback_cost,
            "placeholder",
            "缺少通勤起點或終點座標，暫以佔位值計算",
        )
        return None, None, fallback_cost, "placeholder"

    mode: TravelMode = (
        listing.commute_mode or tenant.commute_mode or assumptions.default_commute_mode
    )
    if listing.commute_mode is None and tenant.commute_mode is None:
        _note(
            result,
            "commute_mode",
            mode,
            "assumed",
            "未指定通勤方式，暫以預設交通模式計算",
        )

    # 單一物件只查一次，避免重複呼叫與重複計費
    commute_res = commute_fn(
        origin=origin,
        destination=destination,
        mode=mode,
        api_key=api_key,
        fetcher=fetcher,
    )
    one_way = commute_res.minutes
    if commute_res.source == "fallback":
        _note(
            result,
            "commute_one_way_minutes",
            one_way,
            "estimated",
            f"通勤時間採用估算備援（{commute_res.reason or 'fallback'}）",
        )

    _note(
        result,
        "commute_days_per_month",
        days,
        "assumed",
        f"每月通勤天數採假設值 {days} 天",
    )
    if cost_per_min == 0.0:
        _note(
            result,
            "commute_cost_per_minute",
            cost_per_min,
            "placeholder",
            "每分鐘通勤成本單價目前為 0.0（佔位），可於假設設定覆寫",
        )

    m_minutes = monthly_commute_minutes(
        one_way_minutes=one_way,
        days_per_month=days,
        round_trip=round_trip,
    )
    m_cost = monthly_commute_cost(
        one_way_minutes=one_way,
        cost_per_minute=cost_per_min,
        days_per_month=days,
        round_trip=round_trip,
    )
    return one_way, m_minutes, m_cost, commute_res.source


# ---------------------------------------------------------------- 單一物件
def _evaluate_into(
    result: ListingResult,
    listing: ListingInput,
    tenant: TenantProfile,
    assumptions: FinanceAssumptions,
    scenario: Scenario,
    commute_fn: Callable[..., CommuteResult] = get_commute_time,
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> None:
    electricity_extra = listing.fee_electricity is not False
    water_extra = listing.fee_water is not False
    gas_included = listing.fee_gas is False

    # 1) 瓦斯（先算，因為選項 A 會輸出電熱水器加計度數給電費）
    if listing.fee_gas is None:
        _ask(result, "fee_gas")
    gas_mode = listing.gas_mode
    if not gas_included and gas_mode is None:
        gas_mode = "fixed"
        reason = "未提供瓦斯計費方式，採規格選項 B 預設固定月費"
        _note(result, "gas_mode", "fixed", "assumed", reason)
        _ask(result, "gas_pricing")
    heater_kwh = listing.water_heater_monthly_kwh
    if gas_included and heater_kwh is None and electricity_extra:
        heater_kwh = assumptions.water_heater_monthly_kwh
        _note(
            result,
            "water_heater_monthly_kwh",
            heater_kwh,
            "assumed",
            "瓦斯已內含但未提供電熱水器加計度數，暫以假設值計入",
        )
        _ask(result, "water_heater_kwh")

    def _gas(mode: str | None):
        return calculate_monthly_gas(
            mode=mode,  # type: ignore[arg-type]
            fee_gas=listing.fee_gas,
            water_heater_monthly_kwh=heater_kwh,
            custom_monthly_fee=listing.gas_custom_monthly_fee,
            bimonthly_cubic_meters=listing.gas_bimonthly_cubic_meters,
            share_count=listing.gas_share_count,
            lamp_type=listing.gas_lamp_type,
        )

    gas = _gas(gas_mode)
    if gas.monthly_gas_bill is None and gas_mode == "bill_share":
        result.missing_info += [f"gas.{m}" for m in gas.missing_info]
        _ask(result, "gas_pricing")
        reason = "依帳單計費的資料不足，改採規格選項 B 預設固定月費"
        _note(result, "gas_mode", "fixed", "assumed", reason)
        gas = _gas("fixed")
    if gas.is_estimated:
        _note(result, "gas_monthly_cost", gas.monthly_gas_bill, "estimated", "使用預設固定月費")
    result.gas_monthly = gas.monthly_gas_bill

    # 2) 電費
    if listing.fee_electricity is None:
        _ask(result, "fee_electricity")
    if not electricity_extra:
        result.electricity_monthly = 0.0
    else:
        kwh = listing.monthly_kwh
        if kwh is None:
            kwh = assumptions.default_monthly_kwh
            _note(result, "monthly_kwh", kwh, "assumed", "未提供每月用電度數，暫以假設值估算")
            _ask(result, "monthly_kwh")
        if scenario.kwh_factor != 1.0:
            kwh = scale_value(kwh, scenario.kwh_factor)
        month = assumptions.month
        if scenario.month_override is not None:
            month = scenario.month_override
        if month is None:
            month = SUMMER_FALLBACK_MONTH
            _note(result, "month", month, "assumed", "未提供計費月份，保守以夏月電價估算")
        if listing.fee_electricity is True and listing.landlord_rate_per_kwh is None:
            _ask(result, "landlord_rate")
        comparison = compare_electricity(
            kwh,
            month,
            landlord_rate_per_kwh=listing.landlord_rate_per_kwh,
            fee_electricity=listing.fee_electricity,
            added_monthly_kwh=gas.added_monthly_kwh or 0.0,
        )
        result.electricity_diff_vs_taipower = comparison.difference
        # 房東另有單價時，實際支出以房東計價為準
        result.electricity_monthly = (
            comparison.landlord_price
            if comparison.landlord_price is not None
            else comparison.taipower_price
        )

    # 3) 水費
    if listing.fee_water is None:
        _ask(result, "fee_water")
    occupants = tenant.occupants
    if (
        water_extra
        and listing.water_fixed_monthly_fee is None
        and listing.water_bimonthly_cubic_meters is None
        and occupants is None
    ):
        occupants = assumptions.default_occupants
        _note(result, "occupants", occupants, "assumed", "未提供同住人數，暫以假設值推估水費")
        _ask(result, "occupants")
    water = estimate_monthly_water(
        fee_water=listing.fee_water,
        fixed_monthly_fee=listing.water_fixed_monthly_fee,
        bimonthly_cubic_meters=listing.water_bimonthly_cubic_meters,
        occupants=occupants,
    )
    if water.monthly_water_bill is None:
        result.missing_info += [f"water.{m}" for m in water.missing_info]
    if water.is_estimated:
        reason = "依人數預設用量推估"
        _note(result, "water_monthly_cost", water.monthly_water_bill, "estimated", reason)
        _ask(result, "water_pricing")
    result.water_monthly = water.monthly_water_bill

    # 4) 學生補貼
    for missing, key in (
        (listing.is_self_reported_rooftop is None, "is_self_reported_rooftop"),
        (tenant.student_category is None, "student_category"),
        (tenant.is_taipei_registered is None, "is_taipei_registered"),
        (listing.city is None, "city"),
    ):
        if missing:
            _ask(result, key)
    subsidy = calculate_student_subsidy(
        monthly_rent=listing.rent_monthly,
        student_category=tenant.student_category,
        city=listing.city,
        is_taipei_registered=tenant.is_taipei_registered,
        is_self_reported_rooftop=listing.is_self_reported_rooftop,
    )
    result.missing_info += [f"subsidy.{m}" for m in subsidy.missing_info]
    result.subsidy_eligible = subsidy.eligible
    subsidy_amount = 0.0 if scenario.disable_subsidy else subsidy.monthly_amount
    result.subsidy_monthly = subsidy_amount

    # 5) 單月總成本
    if listing.rent_monthly is None:
        _ask(result, "rent_monthly")
    if listing.mgmt_fee_monthly is None:
        _ask(result, "mgmt_fee_monthly")
    if listing.deposit_amount is None or listing.lease_months is None:
        _ask(result, "deposit")
    total = calculate_total_monthly_cost(
        rent_monthly=listing.rent_monthly,
        mgmt_fee_monthly=listing.mgmt_fee_monthly,
        monthly_electricity_bill=result.electricity_monthly,
        monthly_water_bill=result.water_monthly,
        monthly_gas_bill=result.gas_monthly,
        other_monthly_fees=listing.other_monthly_fees,
        actual_monthly_subsidy=subsidy_amount,
        deposit_amount=listing.deposit_amount,
        lease_months=listing.lease_months,
    )
    result.missing_info += [f"cost.{m}" for m in total.missing_info]
    result.gross_monthly_cost = total.gross_monthly_cost
    result.included_deposits_monthly_cost = total.included_deposits_monthly_cost
    result.amortized_deposit_monthly = total.amortized_deposit_monthly
    result.net_monthly_cost = total.net_monthly_cost

    # 6) 通勤時間與成本
    one_way, m_minutes, m_cost, c_source = _resolve_commute(
        result=result,
        listing=listing,
        tenant=tenant,
        assumptions=assumptions,
        commute_fn=commute_fn,
        api_key=api_key,
        fetcher=fetcher,
    )
    result.commute_one_way_minutes = one_way
    result.commute_monthly_minutes = m_minutes
    result.commute_monthly_cost = m_cost
    result.commute_source = c_source
    result.ranking_cost = ranking_cost(total.net_monthly_cost, m_cost)


def evaluate_listing(
    listing: ListingInput,
    tenant: TenantProfile,
    assumptions: FinanceAssumptions,
    scenario: Scenario = BASELINE,
    commute_fn: Callable[..., CommuteResult] = get_commute_time,
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> ListingResult:
    """評估單一物件。工具回報資料錯誤（ValueError）時標記為無法排序，不中斷其他物件。"""
    result = ListingResult(listing_id=listing.listing_id, name=listing.name)
    try:
        _evaluate_into(
            result,
            listing,
            tenant,
            assumptions,
            scenario,
            commute_fn=commute_fn,
            api_key=api_key,
            fetcher=fetcher,
        )
    except ValueError as exc:
        result.errors.append(str(exc))
        result.net_monthly_cost = None
        result.ranking_cost = None
    result.rankable = result.ranking_cost is not None
    if not result.rankable:
        result.data_quality = "incomplete"
    elif result.assumptions:
        result.data_quality = "estimated"
    else:
        result.data_quality = "complete"
    return result


# ---------------------------------------------------------------- 多物件
def _build_questions(
    results: list[ListingResult],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    landlord: list[dict[str, Any]] = []
    tenant: list[dict[str, Any]] = []
    seen_tenant: set[str] = set()
    for result in results:
        for key in result.ask_fields:
            audience, text = QUESTIONS.get(key, ("landlord", f"請提供資料：{key}"))
            if audience == "tenant":
                if key not in seen_tenant:
                    seen_tenant.add(key)
                    tenant.append({"field": key, "question": text})
            else:
                landlord.append(
                    {
                        "listing_id": result.listing_id,
                        "name": result.name,
                        "field": key,
                        "question": text,
                    }
                )
    return landlord, tenant


def analyze_sensitivity(
    listings: list[ListingInput],
    tenant: TenantProfile,
    assumptions: FinanceAssumptions,
    base_results: list[ListingResult],
    commute_fn: Callable[..., CommuteResult] = get_commute_time,
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> dict[str, Any]:
    """在不同假設下重算排名，判斷排名是否穩定，並指出最關鍵的不確定因素。"""
    costs = {r.listing_id: r.ranking_cost for r in base_results}
    base_ranking = rank_by_cost([(r.listing_id, r.ranking_cost) for r in base_results])
    scenarios: list[dict[str, Any]] = []
    for scenario in SENSITIVITY_SCENARIOS:
        rerun = [
            evaluate_listing(
                item,
                tenant,
                assumptions,
                scenario,
                commute_fn=commute_fn,
                api_key=api_key,
                fetcher=fetcher,
            )
            for item in listings
        ]
        ranking = rank_by_cost([(r.listing_id, r.ranking_cost) for r in rerun])
        scenarios.append(
            {
                "name": scenario.name,
                "label": scenario.label,
                "ranking": ranking,
                "displacement": rank_displacement(base_ranking, ranking),
                "top1_changed": bool(ranking and base_ranking and ranking[0] != base_ranking[0]),
            }
        )
    max_displacement = max((s["displacement"] for s in scenarios), default=0)
    critical = next((s for s in scenarios if s["displacement"] == max_displacement), None)
    if max_displacement == 0:
        critical = None
    return {
        "base_ranking": base_ranking,
        "stable": max_displacement == 0,
        "top1_stable": not any(s["top1_changed"] for s in scenarios),
        "top_gap": top_gap(costs, base_ranking),
        "most_critical_factor": critical["name"] if critical else None,
        "most_critical_label": critical["label"] if critical else None,
        "scenarios": scenarios,
    }


def run_finance(
    listings: list[dict[str, Any]],
    tenant: dict[str, Any],
    assumptions: dict[str, Any],
    commute_fn: Callable[..., CommuteResult] = get_commute_time,
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> dict[str, Any]:
    """對多個物件做成本試算、排序、問題清單與敏感度分析。"""
    items: list[ListingInput] = []
    for index, raw in enumerate(listings, start=1):
        data = dict(raw)
        data.setdefault("listing_id", f"listing-{index}")
        items.append(_build(ListingInput, data))
    ids = [item.listing_id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"listing_id 不可重複：{ids}")

    tenant_profile = _build(TenantProfile, tenant)
    assumption_set = _build(FinanceAssumptions, assumptions)
    results = [
        evaluate_listing(
            item,
            tenant_profile,
            assumption_set,
            commute_fn=commute_fn,
            api_key=api_key,
            fetcher=fetcher,
        )
        for item in items
    ]

    by_id = {r.listing_id: r for r in results}
    ranking_ids = rank_by_cost([(r.listing_id, r.ranking_cost) for r in results])
    ranking = [
        {
            "rank": position,
            "listing_id": listing_id,
            "name": by_id[listing_id].name,
            "ranking_cost": by_id[listing_id].ranking_cost,
            "net_monthly_cost": by_id[listing_id].net_monthly_cost,
            "commute_one_way_minutes": by_id[listing_id].commute_one_way_minutes,
            "commute_monthly_minutes": by_id[listing_id].commute_monthly_minutes,
            "commute_monthly_cost": by_id[listing_id].commute_monthly_cost,
            "data_quality": by_id[listing_id].data_quality,
        }
        for position, listing_id in enumerate(ranking_ids, start=1)
    ]
    unranked = [
        {
            "listing_id": r.listing_id,
            "name": r.name,
            "missing_info": r.missing_info,
            "errors": r.errors,
        }
        for r in results
        if not r.rankable
    ]
    landlord_questions, tenant_questions = _build_questions(results)

    notes: list[str] = []
    if any(
        e["status"] == "placeholder" and e["field"] == "commute_cost_per_minute"
        for r in results
        for e in r.assumptions
    ):
        notes.append(
            f"每分鐘通勤成本單價目前為 {assumption_set.commute_cost_per_minute}"
            f"（佔位提醒），可於 assumptions 的 commute_cost_per_minute 覆寫。"
        )
    if any(
        e["status"] == "placeholder" and e["field"] != "commute_cost_per_minute"
        for r in results
        for e in r.assumptions
    ):
        notes.append("部分物件缺少通勤起點或終點座標，通勤成本暫以佔位值計算。")
    estimated_count = sum(1 for r in results if r.data_quality == "estimated")
    if estimated_count:
        notes.append(f"{estimated_count} 筆物件含推估或假設值，補齊問題清單後排名可能改變。")

    return {
        "finance_results": [asdict(r) for r in results],
        "finance_ranking": ranking,
        "finance_unranked": unranked,
        "finance_questions_for_landlord": landlord_questions,
        "finance_questions_for_tenant": tenant_questions,
        "finance_sensitivity": analyze_sensitivity(
            items,
            tenant_profile,
            assumption_set,
            results,
            commute_fn=commute_fn,
            api_key=api_key,
            fetcher=fetcher,
        ),
        "finance_notes": notes,
        }