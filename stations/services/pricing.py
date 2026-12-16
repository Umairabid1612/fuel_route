from __future__ import annotations

from decimal import Decimal
from statistics import median


def decimal_median(values: list[Decimal]) -> Decimal:
    distinct = sorted(set(values))
    if not distinct:
        raise ValueError("median of empty sequence")
    mid = median(distinct)
    return mid if isinstance(mid, Decimal) else Decimal(str(mid))


def summarize_prices(values: list[Decimal]) -> dict[str, Decimal | int | bool]:
    distinct = sorted(set(values))
    return {
        "observation_count": len(values),
        "distinct_price_count": len(distinct),
        "min_price": min(distinct),
        "max_price": max(distinct),
        "median_price": decimal_median(values),
        "price_ambiguous": len(distinct) > 1,
    }