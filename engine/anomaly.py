"""Statistical price classification.

A low price is not treated as a pricing error unless the drop is sudden,
large versus the product's own prior median, and backed by enough history.
Compare-at prices are never used as that history.
"""

from dataclasses import dataclass
from datetime import datetime

CLASS_NONE = "none"
CLASS_ORDINARY = "ordinary_promotion"
CLASS_SIGNIFICANT = "significant_clearance"
CLASS_EXCEPTIONAL = "exceptional_clearance"
CLASS_ERROR = "potential_pricing_error"
CLASS_UNVERIFIED = "unverified_anomaly"

ERROR_NOTE = "A potential pricing error is not a confirmed mistake."
UNVERIFIED_NOTE = "An unverified anomaly is not a confirmed pricing error."


@dataclass(frozen=True)
class PricePoint:
    observed_at: datetime
    price_cents: int
    list_price_cents: int | None = None


@dataclass(frozen=True)
class AnomalyConfig:
    min_history: int = 5
    min_span_days: float = 7
    sudden_hours: float = 72
    penny_max_cents: int = 100
    penny_min_baseline_cents: int = 2000


@dataclass(frozen=True)
class AnomalyResult:
    classification: str
    confidence: int
    discount_vs_list: float | None
    discount_vs_history: float | None
    baseline_cents: int | None
    baseline_method: str
    history_count: int
    history_span_days: float | None
    sudden_collapse: bool
    clearance_trend: bool
    penny_candidate: bool
    robust_z: float | None
    reasons: tuple[str, ...]


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    count = len(ordered)
    mid = count // 2
    if count % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _fraction(base: int | None, price: int) -> float | None:
    if base is None or base <= 0:
        return None
    return (base - price) / base


def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, value))


def classify(
    history: list[PricePoint],
    current: PricePoint,
    config: AnomalyConfig | None = None,
) -> AnomalyResult:
    cfg = config or AnomalyConfig()
    ordered = sorted(history, key=lambda point: point.observed_at)
    prices = [point.price_cents for point in ordered]
    count = len(prices)
    reasons: list[str] = []

    list_discount = _fraction(current.list_price_cents, current.price_cents)
    median = _median([float(price) for price in prices]) if prices else None
    baseline = int(round(median)) if median is not None else None
    hist_discount = _fraction(baseline, current.price_cents)

    span_days = None
    if ordered:
        span_days = (
            current.observed_at - ordered[0].observed_at
        ).total_seconds() / 86400

    mad = None
    robust_z = None
    if median is not None and prices:
        mad = _median([abs(price - median) for price in prices])
        if mad == 0:
            if current.price_cents == median:
                robust_z = 0.0
            elif current.price_cents < median:
                robust_z = -10.0
            else:
                robust_z = 10.0
        else:
            robust_z = (current.price_cents - median) / (1.4826 * mad)

    list_inflated = (
        baseline is not None
        and current.list_price_cents is not None
        and current.list_price_cents > baseline * 1.4
    )
    if list_inflated:
        reasons.append(
            "The struck-through price is well above the historical median, so the advertised percent off is not used as evidence."
        )

    previous = ordered[-1] if ordered else None
    sudden = False
    if previous is not None and baseline is not None and median is not None:
        hours = (
            current.observed_at - previous.observed_at
        ).total_seconds() / 3600
        stable_before = previous.price_cents >= median * 0.85
        cliff = (
            current.price_cents <= previous.price_cents * 0.5
            and current.price_cents < median * 0.6
        )
        sudden = stable_before and cliff and 0 < hours <= cfg.sudden_hours

    clearance_trend = False
    if len(prices) >= 3:
        sequence = prices[-3:] + [current.price_cents]
        drops = 0
        increases = 0
        for left, right in zip(sequence, sequence[1:]):
            if right < left * 0.97:
                drops += 1
            elif right > left * 1.03:
                increases += 1
        clearance_trend = drops >= 2 and increases == 0 and not sudden

    penny = (
        baseline is not None
        and current.price_cents <= cfg.penny_max_cents
        and baseline >= cfg.penny_min_baseline_cents
    )

    enough_points = count >= cfg.min_history
    enough_span = span_days is not None and span_days >= cfg.min_span_days
    trusted = enough_points and enough_span
    deep_z = robust_z is not None and robust_z <= -3.5
    hist = hist_discount or 0
    listed = list_discount or 0

    if current.price_cents <= 0:
        classification = CLASS_UNVERIFIED
        confidence = 15
        reasons.append(
            "A zero or negative price is not recorded as a purchasable offer."
        )
    elif not enough_points:
        if listed >= 0.5 or hist >= 0.5:
            classification = CLASS_UNVERIFIED
            confidence = _clamp(int(max(listed, hist) * 35), high=40)
            reasons.append(
                "There are not enough prior prices to separate a pricing error from a promotion or an inflated compare-at price."
            )
        elif listed >= 0.08 or hist >= 0.08:
            classification = CLASS_ORDINARY
            confidence = 22
            reasons.append("The discount is ordinary, and price history is still thin.")
        else:
            classification = CLASS_NONE
            confidence = 0
    elif sudden and hist >= 0.5 and deep_z and trusted:
        classification = CLASS_ERROR
        confidence = 48
        confidence += int(min(hist, 0.95) * 25)
        confidence += min(12, count)
        if robust_z is not None and robust_z <= -5:
            confidence += 8
        if span_days is not None and span_days >= 14:
            confidence += 5
        confidence = _clamp(confidence, high=85)
        reasons.append(
            "The price fell by half or more in one step, from a stable historical level."
        )
        reasons.append(ERROR_NOTE)
    elif sudden and hist >= 0.5 and not trusted:
        classification = CLASS_UNVERIFIED
        confidence = 38
        reasons.append(
            "The last change looks sharp, but the history does not cover the configured minimum span, so this stays unverified."
        )
        reasons.append(UNVERIFIED_NOTE)
    elif hist >= 0.8:
        classification = CLASS_EXCEPTIONAL
        confidence = _clamp(58 + min(12, count))
        if clearance_trend:
            reasons.append(
                "The price stepped down across several readings. That pattern fits clearance better than a one-time pricing error."
            )
        else:
            reasons.append(
                "The price is far below its historical median without a one-step collapse, so it is classified as exceptional clearance."
            )
    elif hist >= 0.5 or (clearance_trend and hist >= 0.4):
        classification = CLASS_SIGNIFICANT
        confidence = _clamp(46 + min(10, count))
        if clearance_trend:
            reasons.append("Repeated step-downs fit a clearance or promotion path.")
        else:
            reasons.append("The price is at least half off its historical median.")
    elif hist >= 0.08 or (listed >= 0.08 and not list_inflated):
        classification = CLASS_ORDINARY
        confidence = 30
        reasons.append("The move is inside the range of an ordinary promotion.")
    elif list_inflated and listed >= 0.5 and hist < 0.15:
        classification = CLASS_ORDINARY
        confidence = 20
        reasons.append(
            "The tag shows a large discount, but observed prices were already near today's price."
        )
    elif listed >= 0.5 and baseline is None:
        classification = CLASS_UNVERIFIED
        confidence = 30
        reasons.append(UNVERIFIED_NOTE)
    else:
        classification = CLASS_NONE
        confidence = 0

    if penny and classification != CLASS_NONE:
        reasons.append(
            "The price is at or below the penny threshold while the historical median is much higher. That can be discontinued stock or a mistake, and it is not confirmed."
        )
        if classification == CLASS_ORDINARY and trusted:
            classification = CLASS_EXCEPTIONAL
            confidence = max(confidence, 60)

    if classification == CLASS_UNVERIFIED and UNVERIFIED_NOTE not in reasons:
        reasons.append(UNVERIFIED_NOTE)

    if not enough_span and enough_points and classification in {
        CLASS_SIGNIFICANT,
        CLASS_EXCEPTIONAL,
        CLASS_ORDINARY,
    }:
        confidence = min(confidence, 50)
        reasons.append(
            "History covers fewer days than the configured minimum, so confidence is capped."
        )

    if classification == CLASS_NONE:
        reasons = []

    method = "no_history"
    if count and not enough_points:
        method = "thin_history"
    elif count and not enough_span:
        method = "short_span"
    elif count:
        method = "historical_median"

    return AnomalyResult(
        classification=classification,
        confidence=confidence,
        discount_vs_list=list_discount,
        discount_vs_history=hist_discount,
        baseline_cents=baseline,
        baseline_method=method,
        history_count=count,
        history_span_days=span_days,
        sudden_collapse=sudden,
        clearance_trend=clearance_trend,
        penny_candidate=penny and classification != CLASS_NONE,
        robust_z=robust_z,
        reasons=tuple(reasons),
    )
