from __future__ import annotations

from fastapi import APIRouter

from akq.signals.strategies import STRATEGIES

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


@router.get("")
def list_strategies() -> list[dict]:
    items = []
    for spec in STRATEGIES.values():
        items.append(
            {
                "strategy_id": spec.strategy_id,
                "label": spec.label,
                "timing_mode": spec.timing_mode,
                "core_weight": spec.core_weight,
                "top_n": spec.top_n,
                "check_news": spec.check_news,
                "use_risk_filters": spec.use_risk_filters,
            }
        )
    return items
