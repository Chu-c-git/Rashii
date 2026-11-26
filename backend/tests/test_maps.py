"""maps 估算版的測試（不呼叫 Google API）。"""

import asyncio

import pytest

from app.tools.maps import (
    build_route_matrix,
    distance_matrix,
    estimate_travel_minutes,
    haversine_km,
)

# 文山區附近的兩個點（約略座標，只用於測試）
JINGMEI_STATION = (24.9929, 121.5408)
NCCU = (24.9873, 121.5763)


def test_haversine_one_degree_latitude_is_about_111_km():
    assert haversine_km((24.0, 121.0), (25.0, 121.0)) == pytest.approx(111.19, abs=0.1)


def test_same_point_takes_zero_minutes():
    assert estimate_travel_minutes(NCCU, NCCU, "walking") == 0


def test_walking_is_slower_than_driving():
    walking = estimate_travel_minutes(JINGMEI_STATION, NCCU, "walking")
    driving = estimate_travel_minutes(JINGMEI_STATION, NCCU, "driving")
    assert walking > driving > 0


def test_transit_includes_waiting_time():
    # 極近的兩點：大眾運輸至少要等車
    a, b = (24.99, 121.54), (24.9901, 121.5401)
    assert estimate_travel_minutes(a, b, "transit") >= 5


def test_build_route_matrix_shape_and_diagonal():
    matrix = build_route_matrix(JINGMEI_STATION, [NCCU, (24.99, 121.56)], "transit")
    assert len(matrix) == 3
    assert all(len(row) == 3 for row in matrix)
    assert all(matrix[i][i] == 0 for i in range(3))
    assert matrix[0][1] == matrix[1][0]  # 估算版是對稱的


def test_distance_matrix_returns_estimates_for_now():
    result = asyncio.run(distance_matrix([JINGMEI_STATION], [NCCU], "driving"))
    assert result == [[estimate_travel_minutes(JINGMEI_STATION, NCCU, "driving")]]
