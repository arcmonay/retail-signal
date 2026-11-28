from datetime import datetime, timedelta, timezone

from engine.anomaly import (
    CLASS_ERROR,
    CLASS_EXCEPTIONAL,
    CLASS_NONE,
    CLASS_ORDINARY,
    CLASS_SIGNIFICANT,
    CLASS_UNVERIFIED,
    ERROR_NOTE,
    UNVERIFIED_NOTE,
    AnomalyConfig,
    PricePoint,
    classify,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def point(day: float, price: int, list_price: int | None = None) -> PricePoint:
    return PricePoint(START + timedelta(days=day), price, list_price)


def test_sudden_collapse_is_a_potential_error_and_not_confirmed():
    history = [point(day, 20000) for day in (0, 10, 20, 30, 40)]
    result = classify(history, point(41, 2000, 20000))
    assert result.classification == CLASS_ERROR
    assert result.sudden_collapse
    assert 50 <= result.confidence <= 85
    assert ERROR_NOTE in result.reasons
    assert result.discount_vs_history is not None
    assert result.discount_vs_history > 0.85


def test_compare_at_without_history_stays_unverified():
    result = classify([], point(0, 1000, 10000))
    assert result.classification == CLASS_UNVERIFIED
    assert result.classification != CLASS_ERROR
    assert result.confidence <= 40
    assert UNVERIFIED_NOTE in result.reasons


def test_stepdown_is_clearance_not_an_error():
    history = [point(0, 12000), point(10, 10000), point(20, 8000), point(30, 6500), point(40, 5200)]
    result = classify(history, point(50, 4000))
    assert result.classification in {CLASS_SIGNIFICANT, CLASS_EXCEPTIONAL}
    assert result.classification != CLASS_ERROR
    assert result.clearance_trend


def test_inflated_list_price_is_not_a_real_discount():
    history = [point(day, 4000) for day in (0, 10, 20, 30, 40)]
    result = classify(history, point(50, 4000, 20000))
    assert result.classification == CLASS_ORDINARY
    assert result.discount_vs_history == 0
    assert result.confidence <= 25
    assert any("struck-through" in reason.lower() for reason in result.reasons)


def test_volatile_history_does_not_become_a_pricing_error():
    history = [point(0, 10000), point(10, 4000), point(20, 11000), point(30, 3500), point(40, 9000)]
    result = classify(history, point(41, 3000))
    assert result.classification != CLASS_ERROR
    assert result.classification == CLASS_SIGNIFICANT


def test_short_span_blocks_the_error_class():
    history = [point(day, 20000) for day in (0, 0.5, 1, 1.5, 2)]
    result = classify(history, point(2.2, 2000))
    assert result.classification == CLASS_UNVERIFIED
    assert result.classification != CLASS_ERROR


def test_penny_candidate_needs_a_high_median():
    history = [point(day, 8000) for day in (0, 10, 20, 30, 40)]
    result = classify(history, point(41, 100))
    assert result.penny_candidate
    assert result.classification == CLASS_ERROR
    assert any("penny" in reason.lower() for reason in result.reasons)


def test_ordinary_ten_percent_move():
    history = [point(day, 10000) for day in (0, 10, 20, 30, 40)]
    result = classify(history, point(50, 9000))
    assert result.classification == CLASS_ORDINARY


def test_flat_price_is_not_an_opportunity():
    history = [point(day, 5000) for day in (0, 10, 20, 30, 40)]
    result = classify(history, point(50, 5000))
    assert result.classification == CLASS_NONE
    assert result.reasons == ()


def test_config_thresholds_are_honored():
    history = [point(day, 10000) for day in (0, 3, 6, 9, 12)]
    strict = AnomalyConfig(min_history=8)
    result = classify(history, point(13, 1000), strict)
    assert result.classification == CLASS_UNVERIFIED
