"""跨 Agent 共用的信心與區間門檻：只放常數，不 import 專案內其他模組。

估價（tools）、Critic、報告彙整與市場分析都引用這裡，避免各處各寫一份而漂移。
"""

WIDE_INTERVAL_RATIO = 0.30  # (上限 - 下限) ÷ 點估計 超過此比例視為「區間很寬」（無單位比例）
WIDE_INTERVAL_MAX_CONFIDENCE = (
    0.65  # 區間很寬時，信心上限（0~1）；估價端封頂於此，Critic 只退回高於此值者
)
LOW_CONFIDENCE = 0.5  # 估價信心低於此值視為低信心（0~1）
MIN_FEATURE_CONFIDENCE = 0.5  # 特徵信心低於此值不採用／退回空間鑑識（0~1）
