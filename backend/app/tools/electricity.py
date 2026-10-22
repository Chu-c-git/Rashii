"""Cost_Calculator：電費精算（台電累進費率 vs 房東自訂每度計價）。"""

from dataclasses import dataclass

# TODO(練習 6)：從台電官網查詢最新「住宅用電」累進費率，填入下表
#   每列：(該級距上限度數，最後一級用 None, 夏月每度單價, 非夏月每度單價)
#   注意：夏月月份定義、計費週期（每月或每兩個月）、級距是以每月還是每期計算，都要查清楚並寫在註解
TAIPOWER_RESIDENTIAL_TIERS: list[tuple[float | None, float, float]] = []
SUMMER_MONTHS: set[int] = set()


@dataclass
class ElectricityCost:
    taipower_price: float
    landlord_price: float | None
    difference: float | None


def taipower_bill(kwh: float, month: int) -> float:
    """依台電累進費率計算單月電費（元）。

    TODO(練習 6)：逐級距累加。先寫 tests/test_electricity.py 裡的測試再實作。
    """
    raise NotImplementedError("TODO(練習 6)")


def compare_electricity(
    kwh: float, month: int, landlord_rate_per_kwh: float | None = None
) -> ElectricityCost:
    """比較台電計價與房東自訂每度計價的差額。

    TODO(練習 6)
    """
    raise NotImplementedError("TODO(練習 6)")
