"""行程管家輸入檢查（SC2）：格式錯要指出哪個欄位，缺資料不算錯。"""

from app.agents.scheduler.request_check import check_schedule_request


def test_valid_request_is_normalized():
    request, errors = check_schedule_request(
        {
            "candidates": [
                {"listing_id": 108, "appointment": "9:30", "window": ["13:00", "18:00"]},
                {"listing_id": "B", "location": [25, 121.55], "asking_rent_ntd": 18000},
            ],
            "constraints": {"available_from": "13:00", "date": "2026-12-12", "mode": "transit"},
        }
    )
    assert errors == []
    assert request["candidates"][0]["listing_id"] == "108"  # 數字編號轉成文字
    assert request["candidates"][0]["appointment"] == "09:30"
    assert request["candidates"][1]["location"] == [25.0, 121.55]


def test_missing_data_is_not_an_error():
    assert check_schedule_request({"candidates": [{"listing_id": "X"}]})[1] == []
    assert check_schedule_request(None) == ({"candidates": [], "constraints": {}}, [])


def test_wrong_formats_are_reported_field_by_field():
    _, errors = check_schedule_request(
        {
            "candidates": [
                {
                    "listing_id": "A",
                    "appointment": "下午兩點",
                    "location": [25.0],
                    "asking_rent_ntd": "18,000",
                    "window": ["18:00", "13:00"],
                },
                "B",
                {"title": "沒有編號"},
            ],
            "constraints": {
                "available_from": "17:00",
                "available_until": "13:00",
                "date": "12/12",
                "mode": "bus",
                "allow_taxi": "yes",
            },
        }
    )
    text = "\n".join(errors)
    for expected in (
        "appointment「下午兩點」不是 HH:MM",
        "location「[25.0]」要是 [緯度, 經度]",
        "asking_rent_ntd「18,000」要是大於 0 的數字",
        "window 的開始 18:00 要早於結束 13:00",
        "第 2 間要是物件資料",
        "第 3 間缺少 listing_id",
        "可用時段的開始 17:00 要早於結束 13:00",
        "date「12/12」要是 YYYY-MM-DD",
        "mode「bus」",
        "allow_taxi「yes」要是 true 或 false",
    ):
        assert expected in text, expected


def test_wrong_container_types():
    assert check_schedule_request("週六下午")[1]
    assert "candidates 要是物件清單" in check_schedule_request({"candidates": "108"})[1][0]
    assert "constraints 要是條件資料" in check_schedule_request({"constraints": [1]})[1][0]
    assert (
        "重複"
        in check_schedule_request({"candidates": [{"listing_id": "A"}, {"listing_id": "A"}]})[1][0]
    )
