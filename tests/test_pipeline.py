import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from engine.alerts import dispatch
from engine.db import alerts, reset_engine
from engine.money import dollars_to_cents, profit_math
from engine.service import ObservationIn, deal_rows, filter_deals, ingest_csv, record_observation, score_offer
from sqlalchemy import func, select

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture()
def session(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("ENGINE_LOOP", "0")
    for key in (
        "BESTBUY_API_KEY",
        "EBAY_CLIENT_ID",
        "EBAY_CLIENT_SECRET",
        "TELEGRAM_BOT_TOKEN",
        "DISCORD_WEBHOOK_URL",
        "SMTP_HOST",
        "HOMEDEPOT_CA_FEED_PATH",
    ):
        monkeypatch.delenv(key, raising=False)
    engine = reset_engine("sqlite://")
    with Session(engine) as db:
        yield db
        db.rollback()


def record(db, *, day, price, sku="HAM-1", upc="012345678905", list_price=None, city=None, store=None, quantity=None, retailer="homedepot_ca", checkout=False, availability=None):
    return record_observation(
        db,
        ObservationIn(
            retailer_id=retailer,
            name="Test hammer",
            price_cents=price,
            sku=sku,
            upc=upc,
            list_price_cents=list_price,
            city=city,
            store_name=store,
            quantity=quantity,
            availability=availability,
            checkout_confirmed=checkout,
            source="user_observed",
            observed_at=START + timedelta(days=day),
            currency="CAD",
        ),
        score=False,
    )


def test_checkout_is_required_before_a_price_is_purchasable(session):
    for day in (0, 10, 20, 30, 40):
        record(session, day=day, price=20000)
    result = record(session, day=41, price=2000, quantity=4, availability="in_stock")
    assert result["inserted"]
    scored = score_offer(session, result["offer_id"])
    rows = filter_deals(deal_rows(session), {"view": "errors"})
    assert scored is not None
    assert len(rows) == 1
    deal = rows[0]
    assert deal["classification"] == "potential_pricing_error"
    assert deal["purchasable"] == 0
    assert "not confirmed" in deal["purchasable_basis"].lower() or "not marked purchasable" in deal["purchasable_basis"].lower()
    assert deal["price_label"] != "Live verified price"
    assert deal["inventory_label"] == "4 units"
    assert deal["confidence"] <= 92
    dispatch(session, [scored])
    dispatch(session, [scored])
    count = session.execute(select(func.count()).select_from(alerts).where(alerts.c.channel == "dashboard")).scalar()
    assert count == 1


def test_feed_does_not_invent_inventory_or_a_pricing_error(session):
    text = """sku,upc,name,price,list_price,currency,city,quantity,checkout_confirmed
ABC-1,012345678905,Feed drill,19.99,199.99,CAD,Montreal,,no
"""
    result = ingest_csv(session, "homedepot_ca", text, source="licensed_feed", score=True)
    assert result["written"] == 1
    assert result["errors"] == []
    deals = filter_deals(deal_rows(session), {"view": "deals"})
    assert len(deals) == 1
    deal = deals[0]
    assert deal["classification"] == "unverified_anomaly"
    assert deal["classification"] != "potential_pricing_error"
    assert deal["inventory_label"] == "Unverified inventory"
    assert deal["purchasable"] == 0
    assert deal["price_label"] == "Licensed feed price"
    assert deal["in_area"] is True


def test_same_day_repeat_does_not_grow_history(session):
    first = record(session, day=1, price=2500, sku="SAME", upc="111222333444")
    second = record(session, day=1, price=2500, sku="SAME", upc="111222333444")
    third = record(session, day=2, price=2500, sku="SAME", upc="111222333444")
    assert first["inserted"]
    assert second["inserted"] is False
    assert third["inserted"]


def test_profit_uses_fees_and_does_not_treat_estimates_as_sales():
    assert dollars_to_cents("$1,299.50") == 129950
    math = profit_math(5000, 15000, 13.25, 30)
    assert math["gross_profit_cents"] == 10000
    assert math["fee_cents"] == int(round(15000 * 0.1325)) + 30
    assert math["profit_after_fees_cents"] == 15000 - math["fee_cents"] - 5000


def test_feed_path_cannot_leave_the_feeds_directory(monkeypatch):
    monkeypatch.setenv("HOMEDEPOT_CA_FEED_PATH", "../secrets.env")
    from engine.connectors import feed_file

    with pytest.raises(ValueError):
        feed_file()
