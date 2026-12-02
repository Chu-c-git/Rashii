"""交通費試算：計程車車資與大眾運輸票價（粗估），給行程管家比較替代方案用。"""

import math

# 台北市計程車費率（資料日期 2026-01；來源：工商時報 2026-01-10 報導
#   https://wantrich.chinatimes.com/news/20260110900091-420501）
#   起程 1.25 公里 85 元，續程每 200 公尺 5 元；夜間 23:00–06:00 每趟加收 20 元
#   TODO：延滯計時費（低速行駛的計時收費）尚未納入，需查台北市交通局公告
TAXI_BASE_FARE = 85  # 元
TAXI_BASE_KM = 1.25  # 公里
TAXI_STEP_METERS = 200  # 公尺
TAXI_STEP_FARE = 5  # 元
TAXI_NIGHT_SURCHARGE = 20  # 元／趟
NIGHT_START_MINUTE = 23 * 60
NIGHT_END_MINUTE = 6 * 60

# 大眾運輸：每段平均票價的粗估值
#   北捷單程 20~65 元，依里程分 10 級、每級加 5 元；台北市公車起價 15 元
#   （來源：https://roo.cash/blog/metro-taipei-article 、公視新聞 https://news.pts.org.tw/article/718309）
#   文山區內短程多落在 15~30 元，取 25 元作為每段的估計值
#   TODO：之後改用 Google Routes API 回傳的實際票價
TRANSIT_FARE_PER_LEG = 25  # 元／段


def is_night(minute: int) -> bool:
    """是否落在計程車夜間加成時段（23:00–06:00）。"""
    return minute >= NIGHT_START_MINUTE or minute < NIGHT_END_MINUTE


def taxi_fare(distance_km: float, night: bool = False) -> int:
    """計程車單趟車資（元）。不足 200 公尺的續程以 200 公尺計。"""
    if distance_km < 0:
        raise ValueError("距離不可為負數")
    fare = TAXI_BASE_FARE
    if distance_km > TAXI_BASE_KM:
        extra_meters = (distance_km - TAXI_BASE_KM) * 1000
        fare += math.ceil(round(extra_meters / TAXI_STEP_METERS, 6)) * TAXI_STEP_FARE
    if night:
        fare += TAXI_NIGHT_SURCHARGE
    return fare


def transit_fare(legs: int) -> int:
    """大眾運輸總票價（元），legs 為搭乘段數。"""
    if legs < 0:
        raise ValueError("段數不可為負數")
    return legs * TRANSIT_FARE_PER_LEG
