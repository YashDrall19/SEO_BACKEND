"""Opportunity scoring strictly preserving missing metrics without fabrication."""

from __future__ import annotations

import math
from typing import Any

from research.models import OpportunityLabel


def score_keyword_opportunity(
    *,
    search_volume: int | float | None,
    kd: float | None,
    cpc: float | None = None,
) -> tuple[float | None, str]:
    """
    Compute 0-100 opportunity score:
      - ease (100 - KD): 50%
      - demand (log-scaled volume): 35%
      - commercial value (CPC): 15%
    Never invent missing metrics; if volume or KD is absent, return (None, 'needs_metrics').
    """
    if search_volume is None or kd is None:
        return None, OpportunityLabel.NEEDS_METRICS

    vol = max(0.0, float(search_volume))
    difficulty = max(0.0, min(100.0, float(kd)))
    cpc_val = max(0.0, float(cpc)) if cpc is not None else 0.0

    ease_component = 100.0 - difficulty
    demand_component = min(100.0, (math.log10(max(vol, 1.0)) / 5.0) * 100.0)
    commercial_component = min(100.0, (cpc_val / 10.0) * 100.0)

    score = round(
        (0.50 * ease_component) + (0.35 * demand_component) + (0.15 * commercial_component),
        2,
    )

    if difficulty <= 35.0 and vol >= 50.0:
        label = OpportunityLabel.LOW_COMP_HIGH_OPP
    else:
        label = OpportunityLabel.STANDARD

    return score, label


def enrich_keyword_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for item in candidates:
        score, label = score_keyword_opportunity(
            search_volume=item.get("search_volume"),
            kd=item.get("kd"),
            cpc=item.get("cpc"),
        )
        enriched.append({**item, "opportunity_score": score, "opportunity_label": label})
    enriched.sort(
        key=lambda x: (x["opportunity_score"] is not None, x["opportunity_score"] or -1.0),
        reverse=True,
    )
    return enriched
