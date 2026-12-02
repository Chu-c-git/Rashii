"""替代方案的總代價：把「錢、時間、放棄的物件、改約的麻煩」換算成同一個單位（元）來比較。

總代價 = 額外花費 + 時間成本 + 放棄物件的損失 + 改約成本

各參數的依據：
- 時間成本 = 分鐘數 × 時薪 × TIME_VALUE_RATIO
    美國運輸部旅行時間價值指引（2016）Table 1：市區個人出行（local personal travel）以時薪 50% 計
    https://www.transportation.gov/sites/dot.gov/files/docs/Revised%20Departmental%20Guidance%20on%20Valuation%20of%20Travel%20Time%20in%20Economic%20Analysis%20-%20September%202016.pdf
- 使用者沒有提供時薪時，以 2026 年基本工資時薪 196 元（2026-01-01 起）作為下限預設值
- 放棄物件的損失 = 該物件優先度 × 改天專程去看它的成本（由呼叫端用實際交通時間與票價算出）
- 改約成本 = 溝通時間 × 時薪 + 房東拒絕機率 × 該物件價值
    溝通時間與拒絕機率「沒有公開資料」，是明確標示的假設，需用敏感度分析檢驗結論是否穩定
"""

from dataclasses import dataclass

TIME_VALUE_RATIO = 0.5  # 交通時間價值占時薪比例（US DOT 2016，local personal travel）
DEFAULT_HOURLY_WAGE_NTD = 196  # 2026 年基本工資時薪（元）

# --- 以下為假設值（無公開資料），簡報需說明並做敏感度分析 ---
RESCHEDULE_EFFORT_MINUTES = 10  # 傳訊息、等回覆、重新確認時間的分鐘數
LANDLORD_REFUSAL_RATE = 0.3  # 房東不同意改約的機率


@dataclass
class CostBreakdown:
    extra_money_ntd: int  # 額外花費（元），可為負：例如比原方案省車資
    time_cost_ntd: int  # 時間成本（元），可為負：例如搭計程車省時間
    dropped_cost_ntd: int  # 放棄物件的損失（元）
    reschedule_cost_ntd: int  # 改約成本（元）
    total_ntd: int  # 總代價（元），越低越好


def time_cost_ntd(minutes: float, hourly_wage_ntd: float) -> float:
    """交通時間換算成金額（元）。"""
    if hourly_wage_ntd < 0:
        raise ValueError("時薪不可為負數")
    return minutes / 60 * hourly_wage_ntd * TIME_VALUE_RATIO


def revisit_cost_ntd(round_trip_minutes: float, round_trip_fare_ntd: float, wage: float) -> float:
    """改天專程去看一間物件的成本（元）＝來回票價＋來回交通時間成本。"""
    if round_trip_minutes < 0 or round_trip_fare_ntd < 0:
        raise ValueError("來回時間與票價不可為負數")
    return round_trip_fare_ntd + time_cost_ntd(round_trip_minutes, wage)


def reschedule_cost_ntd(
    listing_value_ntd: float,
    hourly_wage_ntd: float,
    effort_minutes: float = RESCHEDULE_EFFORT_MINUTES,
    refusal_rate: float = LANDLORD_REFUSAL_RATE,
) -> float:
    """請一位房東改約的期望成本（元）＝溝通時間成本＋拒絕機率 × 該物件價值。

    溝通是主動花的時間，以完整時薪計（不打 TIME_VALUE_RATIO 折扣）。
    """
    if not 0 <= refusal_rate <= 1:
        raise ValueError("拒絕機率必須介於 0 與 1")
    if effort_minutes < 0 or listing_value_ntd < 0 or hourly_wage_ntd < 0:
        raise ValueError("參數不可為負數")
    return effort_minutes / 60 * hourly_wage_ntd + refusal_rate * listing_value_ntd


def score_alternative(
    extra_money_ntd: float,
    extra_minutes: float,
    hourly_wage_ntd: float,
    dropped_value_ntd: float = 0,
    reschedule_ntd: float = 0,
) -> CostBreakdown:
    """彙整單一替代方案的總代價（元）。

    extra_minutes：相對原方案多花的交通分鐘數（省時間就是負數）
    dropped_value_ntd：被放棄物件的價值總和（見 revisit_cost_ntd）
    reschedule_ntd：改約成本總和（見 reschedule_cost_ntd）
    """
    if dropped_value_ntd < 0 or reschedule_ntd < 0:
        raise ValueError("放棄損失與改約成本不可為負數")
    money = round(extra_money_ntd)
    time_cost = round(time_cost_ntd(extra_minutes, hourly_wage_ntd))
    dropped = round(dropped_value_ntd)
    reschedule = round(reschedule_ntd)
    return CostBreakdown(
        extra_money_ntd=money,
        time_cost_ntd=time_cost,
        dropped_cost_ntd=dropped,
        reschedule_cost_ntd=reschedule,
        total_ntd=money + time_cost + dropped + reschedule,
    )
