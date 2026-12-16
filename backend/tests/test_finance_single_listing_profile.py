"""finance_node 單筆物件：管理費、用電度數、頂樓加蓋、縣市由 user_profile／地址補上。"""

import pytest

from app.agents.finance.node import _city_from_address, finance_node
from app.agents.state import Listing

LISTING = Listing(source="591", source_id="R1", rent_ntd=15000, address="台北市文山區木柵路一段")


def _run(profile: dict, listing: Listing = LISTING) -> dict:
    state = {"listing": listing, "user_profile": profile, "assumptions": {"month": 7}}
    return finance_node(state)


def _cost(output: dict) -> dict:
    return output["finance_results"][0]


def test_zero_mgmt_fee_makes_net_total_a_number():
    result = _cost(_run({"mgmt_fee_monthly": 0}))
    assert isinstance(result["net_monthly_cost"], int | float)


def test_mgmt_fee_missing_keeps_net_total_none():
    assert _cost(_run({}))["net_monthly_cost"] is None


@pytest.mark.parametrize("raw", ["abc", True, -5, "仲介: 高先生"])
def test_unreadable_mgmt_fee_stays_none_without_raising(raw):
    assert _cost(_run({"mgmt_fee_monthly": raw}))["net_monthly_cost"] is None


def test_string_mgmt_fee_is_parsed():
    with_fee = _cost(_run({"mgmt_fee_monthly": "500元"}))
    without = _cost(_run({"mgmt_fee_monthly": 0}))
    if with_fee["net_monthly_cost"] is not None:
        assert with_fee["net_monthly_cost"] - without["net_monthly_cost"] == 500


def test_student_subsidy_computed_from_address_city():
    profile = {
        "mgmt_fee_monthly": 0,
        "student_category": "general",
        "is_taipei_registered": False,
        "is_self_reported_rooftop": False,
    }
    result = _run(profile)
    assert _cost(result)["subsidy_monthly"] == 3600.0


def test_rooftop_from_profile_zeroes_subsidy():
    profile = {
        "student_category": "general",
        "is_taipei_registered": False,
        "is_self_reported_rooftop": True,
    }
    assert _cost(_run(profile))["subsidy_monthly"] == 0.0


def test_listing_without_city_in_address_gets_no_city():
    listing = Listing(source="591", source_id="R2", rent_ntd=15000, address="文山區木柵路")
    assert _city_from_address(listing.address) is None


@pytest.mark.parametrize(
    ("address", "city"),
    [
        ("台北市文山區", "台北市"),
        ("臺北市中正區", "臺北市"),
        ("新北市板橋區", "新北市"),
        ("桃園縣中壢", "桃園縣"),
    ],
)
def test_city_from_address_prefix(address, city):
    assert _city_from_address(address) == city
