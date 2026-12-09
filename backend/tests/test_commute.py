"""兩點單趟通勤時間與每月通勤換算測試。

不依賴真實 GOOGLE_MAPS_API_KEY：以假 fetcher 與 monkeypatch 驗證所有分支。
預期分鐘數依估算公式獨立手算：
  分鐘 = ceil(Haversine 距離 km × 繞路係數 ÷ 平均速度 km/h × 60)，距離不為 0 時至少 1 分鐘。
"""

import pytest

from app.tools import commute
from app.tools.commute import (
    CommuteResult,
    estimate_single_commute_minutes,
    get_commute_time,
    haversine_km,
    monthly_commute_cost,
    monthly_commute_minutes,
    seconds_to_minutes,
)

ORIGIN = (25.0330, 121.5654)
DEST = (25.0825, 121.5654)  # 正北約 5.504 km
DEST_DISTANCE_KM = 5.5042


# ---- Haversine ----
def test_haversine_one_degree_latitude() -> None:
    assert haversine_km((0.0, 0.0), (1.0, 0.0)) == pytest.approx(111.195, rel=1e-4)


def test_haversine_same_point_is_zero() -> None:
    assert haversine_km(ORIGIN, ORIGIN) == 0.0


def test_haversine_is_symmetric() -> None:
    assert haversine_km(ORIGIN, DEST) == pytest.approx(haversine_km(DEST, ORIGIN))


# ---- 估算函式 ----
def test_estimate_same_point_is_zero() -> None:
    assert estimate_single_commute_minutes(ORIGIN, ORIGIN) == 0


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("transit", 26), ("driving", 18), ("walking", 80), ("bicycling", 27)],
)
def test_estimate_by_mode(mode: str, expected: int) -> None:
    assert estimate_single_commute_minutes(ORIGIN, DEST, mode) == expected


def test_estimate_default_mode_is_transit() -> None:
    assert estimate_single_commute_minutes(ORIGIN, DEST) == 26


def test_estimate_mode_ordering_walking_slowest_driving_fastest() -> None:
    walking = estimate_single_commute_minutes(ORIGIN, DEST, "walking")
    transit = estimate_single_commute_minutes(ORIGIN, DEST, "transit")
    driving = estimate_single_commute_minutes(ORIGIN, DEST, "driving")
    assert walking > transit > driving
    assert estimate_single_commute_minutes(ORIGIN, DEST, "bicycling") < walking


def test_estimate_distinct_but_tiny_distance_is_at_least_one_minute() -> None:
    near = (25.033001, 121.5654)
    assert estimate_single_commute_minutes(ORIGIN, near, "driving") == 1


def test_estimate_is_symmetric() -> None:
    forward = estimate_single_commute_minutes(ORIGIN, DEST, "transit")
    assert estimate_single_commute_minutes(DEST, ORIGIN, "transit") == forward


@pytest.mark.parametrize("bad", [(91.0, 0.0), (-91.0, 0.0), (0.0, 181.0), (0.0, -181.0)])
def test_estimate_invalid_coordinates_raise(bad: tuple[float, float]) -> None:
    with pytest.raises(ValueError):
        estimate_single_commute_minutes(ORIGIN, bad)


def test_estimate_invalid_mode_raises() -> None:
    with pytest.raises(ValueError):
        estimate_single_commute_minutes(ORIGIN, DEST, "teleport")  # type: ignore[arg-type]


# ---- 秒 → 分鐘 ----
@pytest.mark.parametrize(
    ("seconds", "minutes"), [(0, 0), (1, 1), (59, 1), (60, 1), (61, 2), (1500, 25)]
)
def test_seconds_to_minutes_rounds_up(seconds: int, minutes: int) -> None:
    assert seconds_to_minutes(seconds) == minutes


def test_seconds_to_minutes_negative_raises() -> None:
    with pytest.raises(ValueError):
        seconds_to_minutes(-1)


# ---- 每月通勤時間與成本 ----
def test_monthly_commute_minutes_default_22_days_round_trip() -> None:
    assert monthly_commute_minutes(20) == 880  # 20 × 2 × 22


def test_monthly_commute_minutes_one_way_and_zero_days() -> None:
    assert monthly_commute_minutes(20, days_per_month=10, round_trip=False) == 200
    assert monthly_commute_minutes(20, days_per_month=0) == 0
    assert monthly_commute_minutes(0, days_per_month=22) == 0


@pytest.mark.parametrize(
    ("mins", "days"),
    [(-1, 22), (10, -1)],
)
def test_monthly_commute_minutes_negative_raises(mins: int, days: int) -> None:
    with pytest.raises(ValueError):
        monthly_commute_minutes(mins, days_per_month=days)


def test_monthly_commute_cost_default_rate_is_zero_and_supports_override() -> None:
    assert monthly_commute_cost(20) == 0.0  # 預設每分鐘 0.0
    assert monthly_commute_cost(20, cost_per_minute=2.5, days_per_month=20) == 2000.0  # 20×2×20×2.5


def test_monthly_commute_cost_negative_rate_raises() -> None:
    with pytest.raises(ValueError):
        monthly_commute_cost(20, cost_per_minute=-0.5)


# ---- get_commute_time ----
class _Recorder:
    """假的 fetcher：記錄呼叫並回傳指定值或拋出例外。"""

    def __init__(self, result: int | None = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple] = []

    def __call__(self, origin, destination, mode, api_key):  # noqa: ANN001, ANN204
        self.calls.append((origin, destination, mode, api_key))
        if self.error is not None:
            raise self.error
        return self.result


def test_same_origin_and_destination_is_zero_without_calling_fetcher() -> None:
    fetcher = _Recorder(result=30)
    result = get_commute_time(ORIGIN, ORIGIN, api_key="key", fetcher=fetcher)
    assert isinstance(result, CommuteResult)
    assert result.minutes == 0
    assert result.distance_km == 0.0
    assert fetcher.calls == []


def test_google_result_is_used_when_key_and_fetcher_succeed() -> None:
    fetcher = _Recorder(result=23)
    result = get_commute_time(ORIGIN, DEST, "transit", api_key="secret", fetcher=fetcher)
    assert result.minutes == 23
    assert result.source == "google"
    assert result.reason is None
    assert result.mode == "transit"
    assert result.distance_km == pytest.approx(DEST_DISTANCE_KM, abs=0.01)
    assert fetcher.calls == [(ORIGIN, DEST, "transit", "secret")]


def test_mode_is_passed_to_fetcher_and_result() -> None:
    fetcher = _Recorder(result=12)
    result = get_commute_time(ORIGIN, DEST, "driving", api_key="k", fetcher=fetcher)
    assert result.mode == "driving"
    assert fetcher.calls[0][2] == "driving"


def test_default_mode_is_transit() -> None:
    result = get_commute_time(ORIGIN, DEST, api_key="")
    assert result.mode == "transit"
    assert result.minutes == 26


@pytest.mark.parametrize("key", ["", "   "])
def test_empty_api_key_falls_back_without_calling_fetcher(key: str) -> None:
    fetcher = _Recorder(result=30)
    result = get_commute_time(ORIGIN, DEST, api_key=key, fetcher=fetcher)
    assert fetcher.calls == []
    assert result.source == "fallback"
    assert result.reason == "missing_api_key"
    assert result.minutes == estimate_single_commute_minutes(ORIGIN, DEST)


def test_none_api_key_reads_settings_and_falls_back_when_empty(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(commute, "_default_api_key", lambda: "")
    fetcher = _Recorder(result=30)
    result = get_commute_time(ORIGIN, DEST, api_key=None, fetcher=fetcher)
    assert fetcher.calls == []
    assert result.source == "fallback"
    assert result.reason == "missing_api_key"


def test_none_api_key_uses_settings_key_when_present(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(commute, "_default_api_key", lambda: "from-settings")
    fetcher = _Recorder(result=21)
    result = get_commute_time(ORIGIN, DEST, api_key=None, fetcher=fetcher)
    assert result.source == "google"
    assert result.minutes == 21
    assert fetcher.calls[0][3] == "from-settings"


def test_explicit_empty_key_does_not_read_settings(monkeypatch) -> None:  # noqa: ANN001
    def _boom() -> str:
        raise AssertionError("不應讀取 settings")

    monkeypatch.setattr(commute, "_default_api_key", _boom)
    result = get_commute_time(ORIGIN, DEST, api_key="")
    assert result.reason == "missing_api_key"


def test_fetcher_returns_none_falls_back_with_no_route() -> None:
    result = get_commute_time(ORIGIN, DEST, api_key="k", fetcher=_Recorder(result=None))
    assert result.source == "fallback"
    assert result.reason == "no_route"
    assert result.minutes == estimate_single_commute_minutes(ORIGIN, DEST)


@pytest.mark.parametrize("bad", [0, -5])
def test_fetcher_non_positive_duration_falls_back(bad: int) -> None:
    result = get_commute_time(ORIGIN, DEST, api_key="k", fetcher=_Recorder(result=bad))
    assert result.source == "fallback"
    assert result.reason == "invalid_duration"


@pytest.mark.parametrize("error", [TimeoutError("timeout"), RuntimeError("boom"), ValueError("x")])
def test_fetcher_exception_is_swallowed_and_falls_back(error: Exception) -> None:
    result = get_commute_time(ORIGIN, DEST, api_key="k", fetcher=_Recorder(error=error))
    assert result.source == "fallback"
    assert result.reason == "api_error"
    assert result.minutes == estimate_single_commute_minutes(ORIGIN, DEST)


def test_exception_message_with_key_is_not_leaked_into_reason() -> None:
    error = RuntimeError("GET https://maps.example/?key=SUPER-SECRET failed")
    result = get_commute_time(ORIGIN, DEST, api_key="SUPER-SECRET", fetcher=_Recorder(error=error))
    assert "SUPER-SECRET" not in repr(result)


def test_real_google_fetcher_uses_client_and_falls_back_on_error(monkeypatch) -> None:  # noqa: ANN001
    class _FakeClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        def route_matrix(self, origins, destinations, mode="transit", departure_time=None):  # noqa: ANN002, ANN003
            if self.api_key == "valid-key":
                return [[19]]
            raise commute.MapsError("invalid key")

    monkeypatch.setattr(commute, "_commute_cache", {})
    monkeypatch.setattr(commute, "GoogleMapsClient", _FakeClient)

    assert commute.fetch_google_commute_minutes(ORIGIN, DEST, "transit", "valid-key") == 19
    # 相同參數命中快取，不再建立新 client 或重查
    monkeypatch.setattr(
        commute,
        "GoogleMapsClient",
        lambda _k: (_ for _ in ()).throw(AssertionError("不應重查")),
    )
    assert commute.fetch_google_commute_minutes(ORIGIN, DEST, "transit", "valid-key") == 19

    # 無效金鑰拋出 MapsError，get_commute_time 會捕捉並退回估算值
    monkeypatch.setattr(commute, "_commute_cache", {})
    monkeypatch.setattr(commute, "GoogleMapsClient", _FakeClient)
    result = get_commute_time(ORIGIN, DEST, api_key="bad-key")
    assert result.source == "fallback"
    assert result.reason == "api_error"
    assert result.minutes == 26


@pytest.mark.parametrize(
    ("mode", "expected"), [("transit", 26), ("driving", 18), ("walking", 80), ("bicycling", 27)]
)
def test_fallback_minutes_differ_by_mode(mode: str, expected: int) -> None:
    result = get_commute_time(ORIGIN, DEST, mode, api_key="")  # type: ignore[arg-type]
    assert (result.minutes, result.mode) == (expected, mode)


def test_invalid_mode_raises_even_with_key() -> None:
    with pytest.raises(ValueError):
        get_commute_time(ORIGIN, DEST, "teleport", api_key="k")  # type: ignore[arg-type]


def test_invalid_coordinates_raise() -> None:
    with pytest.raises(ValueError):
            get_commute_time((100.0, 0.0), DEST, api_key="k")