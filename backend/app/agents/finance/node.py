"""5. 財務精算 Agent：每月真實居住成本與推薦排序（報告表 8）。

原則：所有數字都由 tools/ 內的純函式計算，LLM 只負責判斷「缺什麼、怎麼補、要問誰」。

目前是「最小可跑骨架」：節點本身是確定性的（不呼叫 LLM、不需要 API key），
實際流程在 pipeline.py。

輸入（讀取 state 的這些 key；財務專用，尚未列入 state.py，之後要和組內討論再決定是否上收）：
- listings: list[dict]  物件清單（欄位見 pipeline.ListingInput，皆可缺漏）
- tenant: dict          使用者資料（student_category / is_taipei_registered /
                        occupants / commute_destination / commute_mode）
- assumptions: dict     覆寫假設值（見 pipeline.FinanceAssumptions）

輸出（皆以 finance_ 為前綴，避免與其他 Agent 的欄位衝突；金額單位元/月）：
  finance_results / finance_ranking / finance_unranked /
  finance_questions_for_landlord / finance_questions_for_tenant /
  finance_sensitivity / finance_notes

TODO(練習 6 之後)：
- 把純函數用 @tool 包裝（langchain_core.tools.tool），讓 LLM 版節點可以呼叫
- LLM 負責：把問題清單改寫成自然語言、解讀敏感度結果（不得自行算數字）
- 決定是否把 finance_* 欄位正式放進 state.py（需全組討論）
"""

import re

from app.agents.finance.pipeline import run_finance
from app.tools.input_parsing import parse_fee_ntd
from app.tools.maps import GoogleMapsClient, MapsError, get_maps_client


def _value(data: object, *names: str, default=None):
    """從 dict 或 Pydantic 物件讀取欄位，供單筆 listing 轉接使用。"""
    for name in names:
        if isinstance(data, dict) and name in data and data[name] is not None:
            return data[name]
        if not isinstance(data, dict) and hasattr(data, name):
            value = getattr(data, name)
            if value is not None:
                return value
    return default


def _city_from_address(address: object) -> str | None:
    """地址開頭到第一個「市」或「縣」為止（例如「台北市」）；沒有就回 None，不猜。"""
    if not isinstance(address, str):
        return None
    match = re.match(r"\s*(.{1,3}?[市縣])", address)
    return match.group(1) if match else None


def _fill_from_profile(result: dict, profile: dict) -> None:
    """物件本身沒有的欄位，用 user_profile 補上（看不懂的值維持缺漏）。"""
    if result.get("mgmt_fee_monthly") is None:
        fee = parse_fee_ntd(profile.get("mgmt_fee_monthly"))
        if fee is not None:
            result["mgmt_fee_monthly"] = fee
    kwh = profile.get("monthly_kwh")
    if (
        result.get("monthly_kwh") is None
        and isinstance(kwh, int | float)
        and not isinstance(kwh, bool)
    ):
        result["monthly_kwh"] = kwh
    rooftop = profile.get("is_self_reported_rooftop")
    if result.get("is_self_reported_rooftop") is None and isinstance(rooftop, bool):
        result["is_self_reported_rooftop"] = rooftop
    if result.get("city") is None:
        city = _city_from_address(result.get("address"))
        if city is not None:
            result["city"] = city


def _normalize_single_listing(state: dict) -> dict:
    """將總控 State 的單筆 Listing／地點欄位轉成 ListingInput 欄位。"""
    listing = state.get("listing")
    if listing is None:
        return {}

    normalized = dict(listing) if isinstance(listing, dict) else {}
    if not normalized:
        normalized = {
            name: _value(listing, name)
            for name in (
                "listing_id",
                "source",
                "source_id",
                "rent_ntd",
                "rent_monthly",
                "address",
                "area_ping",
                "floor",
                "age_years",
                "room_type",
                "included_fees",
                "service_fee",
                "mgmt_fee_monthly",
                "lat",
                "lng",
            )
            if _value(listing, name) is not None
        }

    listing_id = normalized.get("listing_id") or normalized.get("source_id")
    rent = normalized.get("rent_monthly")
    if rent is None:
        rent = normalized.get("rent_ntd")
    if rent is None:
        rent = state.get("asking_rent_ntd")

    result = dict(normalized)
    if listing_id is not None:
        result["listing_id"] = listing_id
    if rent is not None:
        result["rent_monthly"] = rent

    location = state.get("location")
    if isinstance(location, (list, tuple)) and len(location) >= 2:
        result.setdefault("lat", location[0])
        result.setdefault("lng", location[1])

    _fill_from_profile(result, state.get("user_profile") or {})

    included = set(normalized.get("included_fees") or [])
    included_aliases = {
        "electricity": ("fee_electricity", {"電", "電費"}),
        "water": ("fee_water", {"水", "水費"}),
        "gas": ("fee_gas", {"瓦斯", "瓦斯費"}),
    }
    for _, (field_name, names) in included_aliases.items():
        if any(name in included for name in names) and field_name not in result:
            result[field_name] = False

    return result


def _with_commute_destination(
    tenant: dict, address: object, maps: GoogleMapsClient | None
) -> tuple[dict, str | None]:
    """通勤地址轉座標，補進（複製後的）tenant.commute_destination。

    回傳 (tenant, 失敗說明)；查不到或地圖服務出錯時不丟例外，tenant 維持原樣。
    """
    if not isinstance(address, str) or not address.strip():
        return tenant, None
    if tenant.get("commute_destination") is not None:
        return tenant, None  # 已明確指定通勤終點，以它為準
    maps = maps if maps is not None else get_maps_client()
    if maps is None:
        return tenant, f"未設定地圖服務，無法把通勤地址「{address}」轉成座標，通勤時間未計算。"
    try:
        point = maps.geocode(address)
    except MapsError:
        return tenant, f"通勤地址「{address}」轉座標失敗（地圖服務錯誤），通勤時間未計算。"
    if point is None:
        return tenant, f"查無通勤地址「{address}」的座標，通勤時間未計算。"
    return {**tenant, "commute_destination": (point[0], point[1])}, None


def finance_node(state: dict, maps: GoogleMapsClient | None = None) -> dict:
    """相容多筆 listings 與總控 State 的單筆 listing。

    使用者有 commute_address 且沒有 commute_destination 時，先轉座標再算通勤時間
    （只算時間，不計入成本）。maps 可注入替身，None 時依 .env 建立。
    """
    listings = state.get("listings")
    if listings is None and state.get("listing") is not None:
        listings = [_normalize_single_listing(state)]
    if listings is None:
        listings = []

    tenant = state.get("tenant")
    if tenant is None:
        tenant = state.get("user_profile") or {}
    tenant = dict(tenant)
    address = tenant.get("commute_address") or (state.get("user_profile") or {}).get(
        "commute_address"
    )
    tenant, geocode_note = _with_commute_destination(tenant, address, maps)

    assumptions = state.get("assumptions") or {}
    output = run_finance(
        listings=listings or [],
        tenant=tenant,
        assumptions=assumptions,
    )
    if geocode_note:
        output["finance_notes"] = [*output["finance_notes"], geocode_note]
    return output
