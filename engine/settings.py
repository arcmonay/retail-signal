from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.anomaly import AnomalyConfig
from engine.db import settings

DEFAULTS: dict[str, str] = {
    "min_history": "5",
    "min_span_days": "7",
    "sudden_hours": "72",
    "min_discount_pct": "70",
    "min_profit_cents": "5000",
    "min_return_pct": "100",
    "require_resale_for_threshold": "1",
    "fee_percent": "13.25",
    "fee_fixed_cents": "30",
    "penny_max_cents": "100",
    "penny_min_baseline_cents": "2000",
    "critical_confidence": "60",
    "stale_hours": "36",
    "geo_label": "Greater Montreal",
    "geo_lat": "45.5019",
    "geo_lng": "-73.5674",
    "geo_radius_km": "60",
    "poll_interval_seconds": "3600",
    "dashboard_min_priority": "low",
    "external_min_priority": "medium",
}

INT_KEYS = {
    "min_history",
    "sudden_hours",
    "min_discount_pct",
    "min_profit_cents",
    "min_return_pct",
    "require_resale_for_threshold",
    "fee_fixed_cents",
    "penny_max_cents",
    "penny_min_baseline_cents",
    "critical_confidence",
    "stale_hours",
    "geo_radius_km",
    "poll_interval_seconds",
}
FLOAT_KEYS = {"min_span_days", "fee_percent", "geo_lat", "geo_lng"}


def ensure_settings(session: Session) -> None:
    existing = {
        row["key"]
        for row in session.execute(select(settings.c.key)).mappings().all()
    }
    missing = [
        {"key": key, "value": value}
        for key, value in DEFAULTS.items()
        if key not in existing
    ]
    if missing:
        session.execute(settings.insert(), missing)


def read_settings(session: Session) -> dict:
    ensure_settings(session)
    stored = {
        row["key"]: row["value"]
        for row in session.execute(select(settings.c.key, settings.c.value)).mappings().all()
    }
    merged = dict(DEFAULTS)
    merged.update(stored)
    parsed: dict = {}
    for key, value in merged.items():
        if key in INT_KEYS:
            parsed[key] = int(float(value))
        elif key in FLOAT_KEYS:
            parsed[key] = float(value)
        else:
            parsed[key] = value
    return parsed


def write_settings(session: Session, updates: dict) -> dict:
    unknown = set(updates) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}")
    ensure_settings(session)
    for key, value in updates.items():
        text = str(value)
        if key in INT_KEYS:
            text = str(int(float(value)))
        elif key in FLOAT_KEYS:
            text = str(float(value))
        session.execute(
            settings.update().where(settings.c.key == key).values(value=text)
        )
    return read_settings(session)


def anomaly_config(values: dict) -> AnomalyConfig:
    return AnomalyConfig(
        min_history=values["min_history"],
        min_span_days=values["min_span_days"],
        sudden_hours=values["sudden_hours"],
        penny_max_cents=values["penny_max_cents"],
        penny_min_baseline_cents=values["penny_min_baseline_cents"],
    )
