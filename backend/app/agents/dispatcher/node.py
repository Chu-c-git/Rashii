"""0. 任務分派 Agent：整理兩種入口的輸入，決定這次要派哪些任務（規劃書表 4）。

    入口 A：591 網址 → listing_extractor 擷取；照片抓不到就請使用者上傳
    入口 B：照片 + 地址 + 開價 → 直接整理成 Listing

TODO：
  - 用 LLM 判斷使用者文字是一般聊天還是要分析；一般聊天直接回覆、不分派任務
  - 依使用者目標只排部分任務（例如只問租金是否合理就不排行程）
  - 591 擷取完成後，把 data_conflicts 交給 Critic 與報告彙整
"""

import json

from langchain_core.messages import HumanMessage
from langgraph.types import interrupt

from app.agents.dispatcher.tool_client import ListingTools, get_listing_tools
from app.agents.state import Listing, SupervisorState, TaskName
from app.tools.input_parsing import is_negotiable, parse_rent_ntd
from app.tools.listing_extractor import ListingFetchError, download_photos, parse_591_id
from app.tools.maps import GoogleMapsClient, MapsError, get_maps_client

# A2A 文字 Part 以 JSON 傳入時，接受的欄位
INPUT_KEYS = (
    "listing_url",
    "photos",
    "address",
    "asking_rent_ntd",
    "user_text",
    "schedule_request",
    "user_profile",
)
ANSWER_KEYS = ("photos", "address", "asking_rent_ntd")  # need_input 表單可回填的欄位
ADDRESS_REASON = "需要物件地址才能找附近的比較案例，請補上完整地址（含縣市、路名）。"
RENT_FORMAT_HINT = (
    "開價必須是大於 0 的每月租金，例如 18000、18,000 或 1.8萬（元/月）。"
    "沒有公開開價請留空或填「面議」。"
)


def read_a2a_input(state: SupervisorState) -> dict:
    """A2A 入口：最後一則使用者訊息若是 JSON 物件，取出其中的輸入欄位；否則當作使用者文字。"""
    messages = state.get("messages") or []
    if not messages or not isinstance(messages[-1], HumanMessage):
        return {}
    content = messages[-1].content
    if not isinstance(content, str):
        return {}
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return {"user_text": content}
    if not isinstance(data, dict):
        return {"user_text": content}
    return {k: data[k] for k in INPUT_KEYS if k in data}


def ask_user(inputs: dict, reason: str, fields: list[str]) -> None:
    """暫停流程請使用者補資料，恢復後把回答寫回 inputs。"""
    answer = interrupt({"type": "need_input", "reason": reason, "fields": fields})
    if isinstance(answer, dict):
        inputs.update({k: answer[k] for k in ANSWER_KEYS if k in answer})


def has_invalid_rent(inputs: dict) -> bool:
    """有填開價但看不懂，或不是正數；沒填（None、空字串）與「面議」不算錯。"""
    value = inputs.get("asking_rent_ntd")
    if value is None or (isinstance(value, str) and not value.strip()) or is_negotiable(value):
        return False
    return parse_rent_ntd(value) is None


def plan_tasks(has_photos: bool, wants_schedule: bool) -> list[TaskName]:
    """決定要執行的任務：有照片才估價；財務一律算；有看房需求才排行程。"""
    plan: list[TaskName] = []
    if has_photos:
        plan.append("estimate")
    plan.append("finance")
    if wants_schedule:
        plan.append("scheduler")
    return plan


def geocode_address(maps: GoogleMapsClient | None, address: str | None) -> list[float] | None:
    """地址轉座標；沒有地圖服務或查不到時回傳 None（交給後續 Agent 判斷）。"""
    if maps is None or not address:
        return None
    try:
        point = maps.geocode(address)
    except MapsError:
        return None
    return [point[0], point[1]] if point else None


def rent_conflict_text(listing_rent: int, user_rent: int) -> str:
    """開價不一致的說明文字（聊天補充開價重算時也用它改寫這筆 conflicts）。"""
    return f"開價不一致：591 刊登 {listing_rent:,} 元/月，使用者提供 {user_rent:,} 元/月"


def apply_user_values(listing: Listing, inputs: dict, conflicts: list[str]) -> Listing:
    """使用者的開價與地址優先於 591 刊登值；不同時加一筆 conflicts（報告寫「向房東確認：…」）。"""
    update: dict = {}
    rent = inputs.get("asking_rent_ntd")
    if rent is not None and rent != listing.rent_ntd:
        if listing.rent_ntd is not None:
            conflicts.append(rent_conflict_text(listing.rent_ntd, rent))
        update["rent_ntd"] = rent
    address = (inputs.get("address") or "").strip()
    if address and address != listing.address:
        # 591 地址常省略縣市，互相包含視為同一地址，不當作矛盾
        if listing.address and address not in listing.address and listing.address not in address:
            conflicts.append(f"地址不一致：591 刊登 {listing.address}，使用者提供 {address}")
        update["address"] = address
    return listing.model_copy(update=update)


def dispatcher_node(
    state: SupervisorState,
    maps: GoogleMapsClient | None = None,
    listing_tools: ListingTools | None = None,
) -> dict:
    """整理輸入 → 必要時請使用者補資料 → 定位 → 決定任務。"""
    inputs = {k: state.get(k) for k in INPUT_KEYS if state.get(k) is not None}
    inputs.update(read_a2a_input(state))

    listing: Listing | None = None
    conflicts: list[str] = []
    ask_reason: str | None = None

    url = inputs.get("listing_url")
    if url:
        if parse_591_id(url) is None:
            ask_reason = "目前只支援 591 網址，請改上傳照片並提供地址與開價。"
        else:
            try:
                tools = listing_tools if listing_tools is not None else get_listing_tools()
                parsed = tools.fetch_listing(url)
            except (NotImplementedError, ListingFetchError):
                ask_reason = (
                    "591 網址擷取失敗（可能已下架或無法連線），請改上傳照片並提供地址與開價。"
                )
            else:
                listing = parsed.listing
                conflicts = parsed.conflicts
                profile = inputs.get("user_profile") or {}
                # 使用者自己填的管理費優先；複製後再寫入，不改動傳入的 state
                if parsed.mgmt_fee_monthly is not None and "mgmt_fee_monthly" not in profile:
                    inputs["user_profile"] = {
                        **profile,
                        "mgmt_fee_monthly": parsed.mgmt_fee_monthly,
                    }
                if parsed.photo_urls and not inputs.get("photos"):
                    photos = download_photos(parsed.photo_urls)  # 個別照片失敗會略過
                    if photos:
                        inputs["photos"] = photos

    if not inputs.get("photos"):
        ask_reason = ask_reason or "需要物件照片才能估價，請上傳照片。"
        if has_invalid_rent(inputs):
            ask_reason += RENT_FORMAT_HINT
        ask_user(inputs, ask_reason, list(ANSWER_KEYS))

    while has_invalid_rent(inputs):
        rejected = inputs.pop("asking_rent_ntd")  # 使用者不重填就當作沒提供開價
        ask_user(inputs, f"{RENT_FORMAT_HINT}（收到：{rejected}）", ["asking_rent_ntd"])
    # 一律寫回（含 None），蓋掉 State 裡原本的字串
    inputs["asking_rent_ntd"] = parse_rent_ntd(inputs.get("asking_rent_ntd"))

    maps = maps if maps is not None else get_maps_client()

    def current_address() -> str | None:
        """定位用的地址：使用者提供的優先，否則用 591 刊登地址（與最後寫進 listing 的一致）。"""
        return inputs.get("address") or (listing.address if listing else None)

    location = geocode_address(maps, current_address())
    asked_address = False
    # 有照片（會估價）卻定位不到：請使用者補地址，只問一次；沒有地圖服務又已有地址時，問了也沒用
    if location is None and inputs.get("photos") and (maps is not None or not current_address()):
        asked_address = True
        ask_user(inputs, ADDRESS_REASON, ["address"])
        location = geocode_address(maps, current_address())
    if asked_address and location is None:
        shown = (current_address() or "").strip()
        conflicts.append(
            f"物件的完整地址（「{shown}」查不到位置，無法比對附近行情）"
            if shown
            else "物件的完整地址（尚未提供，無法比對附近行情）"
        )

    if listing is None:
        listing = Listing(
            source="user", rent_ntd=inputs["asking_rent_ntd"], address=inputs.get("address")
        )
    else:
        listing = apply_user_values(listing, inputs, conflicts)

    return {
        **inputs,
        "listing": listing,
        "location": location,
        "data_conflicts": conflicts,
        "task_plan": plan_tasks(bool(inputs.get("photos")), bool(inputs.get("schedule_request"))),
    }
