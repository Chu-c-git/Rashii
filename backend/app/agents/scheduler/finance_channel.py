"""行程管家與財務精算 Agent 的協商管道。

兩者都在 Rashii 系統內部，所以直接在程式內呼叫（A2A 只用在整個系統的最外層）。
財務精算 Agent 正式版完成前，先由 finance_proxy.review_drop_proposal 代為審查；
正式版完成後，只要提供同樣的 review() 介面，行程管家不需要修改。
"""

from typing import Protocol

from app.agents.scheduler.finance_proxy import review_drop_proposal
from app.agents.scheduler.state import AgentMessage, CandidateInput


class FinanceReviewer(Protocol):
    def review(self, proposal: AgentMessage, candidates: list[CandidateInput]) -> AgentMessage:
        """審查剔除物件的提議，回覆 accept 或 reject（附理由）。"""


class LocalFinanceReviewer:
    def review(self, proposal, candidates):
        return review_drop_proposal(proposal, candidates)


def get_finance_reviewer() -> FinanceReviewer:
    return LocalFinanceReviewer()
