"""財務精算協商介面（暫代版）的測試。"""

from app.agents.scheduler.finance_proxy import review_drop_proposal


def proposal(listing_id):
    return {
        "sender": "scheduler",
        "receiver": "finance",
        "performative": "propose",
        "content": {"drop": listing_id},
        "reason": "時段衝突",
    }


CANDIDATES = [
    {"listing_id": "A", "monthly_cost_ntd": 21180},
    {"listing_id": "B", "monthly_cost_ntd": 18250},
    {"listing_id": "C"},  # 沒有成本資料
]


def test_rejects_dropping_the_cheapest_listing():
    reply = review_drop_proposal(proposal("B"), CANDIDATES)
    assert reply["sender"] == "finance"
    assert reply["receiver"] == "scheduler"
    assert reply["performative"] == "reject"
    assert reply["content"]["gap_to_next_ntd"] == 2930


def test_accepts_dropping_a_more_expensive_listing():
    assert review_drop_proposal(proposal("A"), CANDIDATES)["performative"] == "accept"


def test_does_not_object_without_cost_data():
    reply = review_drop_proposal(proposal("C"), CANDIDATES)
    assert reply["performative"] == "accept"
    assert "沒有成本資料" in reply["reason"]
