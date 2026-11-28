import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager, contextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.alerts import dispatch
from engine.catalog import RETAILERS
from engine.config import load_dotenv
from engine.connectors import bestbuy_status, ebay_status, feed_file, homedepot_status
from engine.db import alerts, get_engine, init_db, offers, watchlist
from engine.money import dollars_to_cents
from engine.service import (
    ObservationIn,
    add_comp,
    add_watch,
    categories,
    deal_rows,
    filter_deals,
    history_for_offer,
    list_watch,
    offer_histories,
    recent_runs,
    record_observation,
    score_offer,
    store_inventory,
)
from engine.settings import ensure_settings, read_settings, write_settings
from engine.worker import run_once

log = logging.getLogger("retail-signal")
STATUS_FOR = {
    "homedepot_ca": homedepot_status,
    "bestbuy_us": bestbuy_status,
    "ebay_ca": ebay_status,
}


def guard(request: Request) -> None:
    expected = os.environ.get("ENGINE_TOKEN", "")
    if not expected:
        return
    supplied = request.headers.get("x-engine-token", "")
    if not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Engine token was rejected.")


@contextmanager
def db():
    init_db()
    session = Session(get_engine())
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_dotenv()
    init_db()
    with Session(get_engine()) as session:
        ensure_settings(session)
        session.commit()
    stop = threading.Event()

    def _loop() -> None:
        while not stop.is_set():
            try:
                run_once()
            except Exception:
                log.exception("monitor run failed")
            interval = 3600
            try:
                with Session(get_engine()) as session:
                    interval = int(read_settings(session)["poll_interval_seconds"])
            except Exception:
                interval = 3600
            stop.wait(max(30, interval))

    if os.environ.get("ENGINE_LOOP", "1") == "1":
        threading.Thread(target=_loop, name="monitor", daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Retail Signal", lifespan=lifespan)


class ObservationBody(BaseModel):
    retailer_id: str
    name: str
    price: str
    sku: str | None = None
    upc: str | None = None
    manufacturer: str | None = None
    model_number: str | None = None
    category: str | None = None
    list_price: str | None = None
    currency: str = "CAD"
    url: str | None = None
    image_url: str | None = None
    store_name: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None
    quantity: int | None = None
    availability: str | None = None
    pickup: bool | None = None
    delivery: bool | None = None
    online_only: bool | None = None
    saw_it_myself: bool = False
    checkout_confirmed: bool = False


class WatchBody(BaseModel):
    retailer_id: str
    sku: str | None = None
    upc: str | None = None
    name: str | None = None
    note: str | None = None


class CompBody(BaseModel):
    upc: str
    price: str
    currency: str = "CAD"
    source: str = "user_estimate"
    title: str | None = None
    url: str | None = None
    note: str | None = None


class SettingsBody(BaseModel):
    values: dict[str, str | int | float] = Field(default_factory=dict)


def _tri(value: bool | None) -> int | None:
    if value is None:
        return None
    return 1 if value else 0


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/retailers")
def list_retailers(request: Request) -> dict:
    guard(request)
    items = []
    for spec in RETAILERS:
        status = STATUS_FOR[spec.id]() if spec.id in STATUS_FOR else {
            "state": "unavailable",
            "detail": "No automatic collection is connected.",
        }
        items.append(
            {
                "id": spec.id,
                "name": spec.name,
                "country": spec.country,
                "role": spec.role,
                "collection": spec.collection,
                "limitation": spec.limitation,
                "state": status["state"],
                "detail": status["detail"],
            }
        )
    return {"items": items}


@app.get("/overview")
def overview(request: Request) -> dict:
    guard(request)
    with db() as session:
        rows = deal_rows(session)
        unseen = session.execute(
            select(alerts.c.id).where(alerts.c.channel == "dashboard", alerts.c.seen == 0)
        ).all()
        runs = recent_runs(session)
    return {
        "deals": len(filter_deals(rows, {"view": "deals"})),
        "errors": len(filter_deals(rows, {"view": "errors"})),
        "clearance": len(filter_deals(rows, {"view": "clearance"})),
        "penny": len(filter_deals(rows, {"view": "penny"})),
        "resale": len(filter_deals(rows, {"view": "resale"})),
        "unseen_alerts": len(unseen),
        "last_run": runs[0] if runs else None,
    }


@app.get("/opportunities")
def list_opportunities(request: Request) -> dict:
    guard(request)
    params = request.query_params
    filters = {
        "view": params.get("view") or "deals",
        "retailer": params.get("retailer") or None,
        "category": params.get("category") or None,
        "q": params.get("q") or None,
        "geo": params.get("geo") or "all",
        "inventory": params.get("inventory") or "any",
    }
    if params.get("min_discount"):
        filters["min_discount"] = float(params["min_discount"])
    if params.get("min_profit"):
        filters["min_profit_cents"] = dollars_to_cents(params["min_profit"])
    if params.get("min_confidence"):
        filters["min_confidence"] = int(params["min_confidence"])
    with db() as session:
        items = filter_deals(deal_rows(session), filters)
        cats = categories(session)
    return {"items": items, "count": len(items), "categories": cats}


@app.get("/offers/{offer_id}/history")
def offer_history(offer_id: str, request: Request) -> dict:
    guard(request)
    with db() as session:
        payload = history_for_offer(session, offer_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    return payload


@app.get("/history")
def histories(request: Request) -> dict:
    guard(request)
    with db() as session:
        return {"items": offer_histories(session)}


@app.get("/inventory")
def inventory(request: Request) -> dict:
    guard(request)
    with db() as session:
        items = store_inventory(session)
    geo = request.query_params.get("geo") or "all"
    if geo == "local":
        items = [item for item in items if item["in_area"] is not False]
    return {"items": items}


@app.get("/settings")
def get_settings(request: Request) -> dict:
    guard(request)
    with db() as session:
        values = read_settings(session)
    return {
        "values": values,
        "channels": {
            "telegram": bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")),
            "discord": bool(os.environ.get("DISCORD_WEBHOOK_URL")),
            "email": bool(
                os.environ.get("SMTP_HOST")
                and os.environ.get("ALERT_EMAIL_TO")
                and (os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER"))
            ),
        },
    }


@app.put("/settings")
def put_settings(body: SettingsBody, request: Request) -> dict:
    guard(request)
    with db() as session:
        try:
            values = write_settings(session, body.values)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        for offer_id in session.execute(select(offers.c.id)).scalars().all():
            score_offer(session, offer_id)
    return {"values": values}


@app.post("/observations")
def post_observation(body: ObservationBody, request: Request) -> dict:
    guard(request)
    if not body.saw_it_myself:
        raise HTTPException(
            status_code=400,
            detail="Confirm that you personally observed this price. The monitor will not fetch it for you.",
        )
    try:
        price_cents = dollars_to_cents(body.price)
        list_cents = dollars_to_cents(body.list_price) if body.list_price else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db() as session:
        try:
            result = record_observation(
                session,
                ObservationIn(
                    retailer_id=body.retailer_id,
                    name=body.name,
                    price_cents=price_cents,
                    sku=body.sku,
                    upc=body.upc,
                    manufacturer=body.manufacturer,
                    model_number=body.model_number,
                    category=body.category,
                    list_price_cents=list_cents,
                    currency=body.currency.upper(),
                    url=body.url,
                    image_url=body.image_url,
                    store_name=body.store_name,
                    city=body.city,
                    region=body.region,
                    postal_code=body.postal_code,
                    quantity=body.quantity,
                    availability=body.availability,
                    pickup=_tri(body.pickup),
                    delivery=_tri(body.delivery),
                    online_only=_tri(body.online_only),
                    checkout_confirmed=body.checkout_confirmed,
                    source="user_observed",
                ),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if result["opportunity_id"]:
            dispatch(session, [result["opportunity_id"]])
    return result


@app.post("/feeds/homedepot-ca")
async def upload_feed(request: Request) -> dict:
    guard(request)
    body = await request.body()
    if len(body) > 20_000_000:
        raise HTTPException(status_code=413, detail="Feed is larger than 20 MB.")
    path = feed_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return run_once()


@app.post("/worker/run")
def run_worker(request: Request) -> dict:
    guard(request)
    return run_once()


@app.get("/watchlist")
def get_watch(request: Request) -> dict:
    guard(request)
    with db() as session:
        return {"items": list_watch(session)}


@app.post("/watchlist")
def post_watch(body: WatchBody, request: Request) -> dict:
    guard(request)
    with db() as session:
        try:
            item_id = add_watch(session, body.retailer_id, body.sku, body.upc, body.name, body.note)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": item_id}


@app.delete("/watchlist/{item_id}")
def delete_watch(item_id: int, request: Request) -> dict:
    guard(request)
    with db() as session:
        session.execute(watchlist.delete().where(watchlist.c.id == item_id))
    return {"ok": True}


@app.post("/resale-comps")
def post_comp(body: CompBody, request: Request) -> dict:
    guard(request)
    try:
        price_cents = dollars_to_cents(body.price)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db() as session:
        try:
            item_id = add_comp(
                session,
                upc=body.upc,
                price_cents=price_cents,
                currency=body.currency.upper(),
                source=body.source,
                completed_sale=body.source == "imported_sale",
                title=body.title,
                url=body.url,
                note=body.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": item_id}


@app.get("/alerts")
def get_alerts(request: Request) -> dict:
    guard(request)
    with db() as session:
        rows = session.execute(select(alerts).order_by(alerts.c.id.desc()).limit(200)).mappings().all()
    items = []
    for row in rows:
        item = dict(row)
        items.append(item)
    return {"items": items}


@app.post("/alerts/{alert_id}/seen")
def see_alert(alert_id: int, request: Request) -> dict:
    guard(request)
    with db() as session:
        session.execute(alerts.update().where(alerts.c.id == alert_id).values(seen=1))
    return {"ok": True}


@app.get("/runs")
def runs(request: Request) -> dict:
    guard(request)
    with db() as session:
        return {"items": recent_runs(session)}
