from decimal import Decimal

from stations.services.pricing import decimal_median, summarize_prices


def test_median_uses_distinct_values_only():
    values = [Decimal("3.10"), Decimal("3.20"), Decimal("3.10")]
    assert decimal_median(values) == Decimal("3.15")


def test_summarize_flags_ambiguity():
    summary = summarize_prices([Decimal("2.5"), Decimal("2.6")])
    assert summary["price_ambiguous"] is True
    assert summary["distinct_price_count"] == 2