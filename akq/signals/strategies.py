from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from akq.signals.indices import V6_DEFAULT_CORE_INDEX


@dataclass(frozen=True)
class ScoreWeights:
    mom_60: float = 1.0
    mom_120: float = 1.0
    rev_5: float = 0.25
    vol_20: float = -0.5
    liq_amount_20: float = 0.0


@dataclass(frozen=True)
class StrategySpec:
    strategy_id: str
    label: str
    timing_mode: str  # v1 | v2 | v2_floor
    score_weights: ScoreWeights
    use_risk_filters: bool = False
    check_news: bool = False
    core_weight: Optional[float] = None  # None=全股票；1.0=纯核心
    core_index: Optional[str] = None  # 核心宽基（None=沿用择时指数）
    top_n: int = 60
    use_northbound: bool = False


def resolve_core_index(spec: StrategySpec, timing_index: str) -> str:
    """核心宽基：v5/v6 默认中证500；v7/v8 默认中证红利；择时闸门仍用 timing_index。"""
    if spec.core_index:
        return spec.core_index
    if spec.strategy_id in ("v5", "v6"):
        return V6_DEFAULT_CORE_INDEX
    if spec.strategy_id in ("v7", "v7f", "v8"):
        return "csi000922"
    return timing_index


V1_MOMENTUM = StrategySpec(
    strategy_id="v1",
    label="动量选股+MA200",
    timing_mode="v1",
    score_weights=ScoreWeights(),
)

V2_DEFENSIVE = StrategySpec(
    strategy_id="v2",
    label="多层闸门+避雷",
    timing_mode="v2",
    score_weights=ScoreWeights(),
    use_risk_filters=True,
    check_news=False,
)

V4_MEAN_REVERT = StrategySpec(
    strategy_id="v4",
    label="温和反转",
    timing_mode="v2",
    score_weights=ScoreWeights(mom_60=0.0, mom_120=1.0, rev_5=0.8, vol_20=-0.8, liq_amount_20=0.3),
    use_risk_filters=True,
    check_news=False,
)

V5_CORE_SATELLITE = StrategySpec(
    strategy_id="v5",
    label="核心卫星70/30·中证500",
    timing_mode="v2",
    score_weights=ScoreWeights(),
    use_risk_filters=True,
    check_news=False,
    core_weight=0.7,
    top_n=10,
)

V6_EASY_CARE = StrategySpec(
    strategy_id="v6",
    label="省心守护90/10·中证500核心",
    timing_mode="v2",
    score_weights=ScoreWeights(
        mom_60=0.5,
        mom_120=1.0,
        rev_5=0.0,
        vol_20=-0.3,
        liq_amount_20=0.5,
    ),
    use_risk_filters=True,
    check_news=True,
    core_weight=0.9,
    top_n=3,
)

# Phase1：红利核心底座（卫星权重=0）；闸门 A/B 在红利上推荐 v2_floor
V7_DIVIDEND_CORE = StrategySpec(
    strategy_id="v7",
    label="红利核心100%·中证红利+v2保底闸门",
    timing_mode="v2_floor",
    score_weights=ScoreWeights(mom_60=0.0, mom_120=0.0, rev_5=0.0, vol_20=0.0, liq_amount_20=0.0),
    use_risk_filters=True,
    check_news=False,
    core_weight=1.0,
    core_index="csi000922",
    top_n=1,
)

# 对照：同红利核心 + 原版可清零 v2（用于敏感度）
V7F_DIVIDEND_FLOOR = StrategySpec(
    strategy_id="v7f",
    label="红利核心100%·原版v2闸门(可清零)",
    timing_mode="v2",
    score_weights=ScoreWeights(mom_60=0.0, mom_120=0.0, rev_5=0.0, vol_20=0.0, liq_amount_20=0.0),
    use_risk_filters=True,
    check_news=False,
    core_weight=1.0,
    core_index="csi000922",
    top_n=1,
)

# Phase2：低波/短反转卫星（IC 已过线；去掉负 IC 的流动性；卫星 ≤5% 实验）
# 注意：10% 卫星回测样本期内拖累绝对收益，默认不进 daily，仅作实验仓
V8_DIV_LOWVOL = StrategySpec(
    strategy_id="v8",
    label="红利核心95/5·低波短反转卫星(实验)",
    timing_mode="v2_floor",
    score_weights=ScoreWeights(
        mom_60=0.0,
        mom_120=0.0,
        rev_5=0.5,
        vol_20=-1.5,
        liq_amount_20=0.0,  # IC 强负，禁用
    ),
    use_risk_filters=True,
    check_news=False,
    core_weight=0.95,
    core_index="csi000922",
    top_n=5,
)

STRATEGIES: dict[str, StrategySpec] = {
    s.strategy_id: s
    for s in (
        V1_MOMENTUM,
        V2_DEFENSIVE,
        V4_MEAN_REVERT,
        V5_CORE_SATELLITE,
        V6_EASY_CARE,
        V7_DIVIDEND_CORE,
        V7F_DIVIDEND_FLOOR,
        V8_DIV_LOWVOL,
    )
}


def get_strategy(strategy_id: str) -> StrategySpec:
    if strategy_id not in STRATEGIES:
        raise ValueError(f"未知策略 {strategy_id!r}，可选：{list(STRATEGIES)}")
    return STRATEGIES[strategy_id]
