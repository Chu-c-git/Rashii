"""State 契約的測試：Listing 新欄位、CriticIssueCode 與 FinanceResult 結構。"""

import pytest
from pydantic import ValidationError

from app.agents.state import CriticIssue, FinanceResult, Listing, SupervisorState


def test_listing_new_fields_default_none():
    listing = Listing(source="591")
    assert listing.floor is None
    assert listing.age_years is None
    assert listing.room_type is None


def test_listing_new_fields_accept_values():
    listing = Listing(source="591", floor=3, age_years=12.5, room_type="獨立套房")
    assert listing.floor == 3
    assert listing.age_years == 12.5
    assert listing.room_type == "獨立套房"


def test_listing_rejects_unknown_room_type():
    with pytest.raises(ValidationError):
        Listing(source="591", room_type="車位")


def test_critic_issue_accepts_high_dispersion():
    issue = CriticIssue(target="market", code="high_dispersion", message="租金離散度過高")
    assert issue.code == "high_dispersion"


def test_finance_result_shape():
    result: FinanceResult = {
        "monthly_cost": {"rent_ntd": 15000.0, "net_total_ntd": 16200.0, "data_quality": "complete"},
        "finance_ranking": [{"rank": 1, "listing_id": "a"}],
        "finance_notes": [],
    }
    assert result["monthly_cost"]["net_total_ntd"] == 16200.0
    assert "finance_result" in SupervisorState.__annotations__
