"""財務精算 Agent 的協商介面（暫代版）。

行程管家想剔除某間物件時，會先發「提議」給財務精算 Agent，由它從成本角度回覆同意或反對。
目前財務精算 Agent 由其他組員開發中，這裡先用簡單規則代替它回覆，讓協商流程能跑起來。
之後改接財務精算 Agent 的真正判斷時，介面維持 review_drop_proposal 不變（見 docs/roadmap.md）。

暫代規則：
  - 要剔除的物件「每月真實居住成本」是所有候選中最低的 → 反對，附上和第二名的差距
  - 沒有成本資料 → 不反對，但說明無法評估
  - 其他 → 同意
"""

from app.agents.scheduler.state import AgentMessage, CandidateInput


def review_drop_proposal(proposal: AgentMessage, candidates: list[CandidateInput]) -> AgentMessage:
    """回覆行程管家「剔除物件」的提議。"""
    listing_id = proposal["content"]["drop"]
    titles = {c["listing_id"]: c.get("title") for c in candidates}
    name = titles.get(listing_id) or listing_id  # 理由是給使用者看的，有名稱就用名稱
    costs = {
        c["listing_id"]: c["monthly_cost_ntd"]
        for c in candidates
        if c.get("monthly_cost_ntd") is not None
    }

    def reply(performative, reason: str, **content) -> AgentMessage:
        return {
            "sender": "finance",
            "receiver": proposal["sender"],
            "performative": performative,
            "content": {"drop": listing_id, **content},
            "reason": reason,
        }

    if listing_id not in costs:
        return reply("accept", f"{name} 沒有成本資料，無法從成本角度評估，不反對。")

    ranked = sorted(costs, key=costs.get)
    if ranked[0] == listing_id and len(ranked) > 1:
        gap = costs[ranked[1]] - costs[listing_id]
        return reply(
            "reject",
            f"{name} 每月真實居住成本 {costs[listing_id]:,} 元，是所有候選中最低的，"
            f"比第二名少 {gap:,} 元，不建議剔除。",
            monthly_cost_ntd=costs[listing_id],
            gap_to_next_ntd=gap,
        )
    return reply(
        "accept",
        f"{name} 每月真實居住成本 {costs[listing_id]:,} 元，"
        f"在 {len(ranked)} 間中排第 {ranked.index(listing_id) + 1}，同意剔除。",
        monthly_cost_ntd=costs[listing_id],
    )
