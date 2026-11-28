import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from engine.anomaly import CLASS_ERROR, CLASS_NONE, classify
from engine.catalog import BY_ID, CLASS_LABELS, PRIORITY_RANK
from engine.db import (
    alerts,
    connector_runs,
    observations,
    offers,
    opportunities,
    products,
    resale_comps,
    retailers,
    stores,
    watchlist,
)
from engine.feeds import parse_feed
from engine.geo import in_area
from engine.money import profit_math
from engine.settings import anomaly_config, read_settings

ALLOWED_SOURCES = {"licensed_feed", "user_observed", "official_api"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _id(*parts: str, length: int = 24) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return digest[:length]


def _digits(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    return digits or None


def match_key(sku: str | None, upc: str | None) -> str:
    if sku and sku.strip():
        return "sku:" + re.sub(r"\s+", "", sku).upper()
    digits = _digits(upc)
    if digits:
        return "upc:" + digits
    raise ValueError("A SKU or a UPC is required so later prices attach to the same product.")


def store_identity(external_id: str | None, name: str | None, city: str | None) -> str:
    if external_id and external_id.strip():
        return "id:" + external_id.strip()
    if name and name.strip():
        city_part = (city or "").strip().lower()
        return "name:" + name.strip().lower() + "|" + city_part
    if city and city.strip():
        return "city:" + city.strip().lower()
    return ""


def normalize_inventory(raw: str | None, qty: int | None) -> tuple[str, int | None, str]:
    token = (raw or "").strip().lower().replace("-", " ").replace("_", " ")
    token = re.sub(r"\s+", " ", token)
    mapped = {
        "in stock": "in_stock",
        "instock": "in_stock",
        "available": "in_stock",
        "yes": "in_stock",
        "out of stock": "out_of_stock",
        "outofstock": "out_of_stock",
        "unavailable": "out_of_stock",
        "sold out": "out_of_stock",
        "no": "out_of_stock",
        "limited": "limited",
        "low": "limited",
    }.get(token)
    if mapped and qty is not None:
        return mapped, qty, "verified"
    if mapped:
        return mapped, None, "status_only"
    if qty is None:
        return "unknown", None, "unverified"
    if qty <= 0:
        return "out_of_stock", qty, "verified"
    return "in_stock", qty, "verified"


def inventory_label(status: str, qty: int | None, verification: str) -> str:
    if verification == "verified" and qty is not None:
        return f"{qty} units"
    if verification == "status_only":
        words = status.replace("_", " ")
        return f"Status reported as {words}. Unit count unverified."
    return "Unverified inventory"


def price_label(source: str, purchasable: int, observed_at: datetime, stale_hours: int, now: datetime) -> str:
    age_hours = (now - observed_at).total_seconds() / 3600
    if age_hours > stale_hours:
        return "Historical price"
    if purchasable:
        return "Live verified price"
    if source == "official_api":
        return "Official API price"
    if source == "licensed_feed":
        return "Licensed feed price"
    if source == "user_observed":
        return "User-observed price"
    return "Unverified price"


def purchasable_basis(source: str, checkout_confirmed: bool) -> tuple[int, str]:
    if checkout_confirmed:
        return 1, "Checkout was confirmed by the person who recorded this price."
    if source == "official_api":
        return 0, "Official API price. Checkout was not confirmed, so this is not marked purchasable."
    if source == "licensed_feed":
        return 0, "Licensed feed price. Checkout was not confirmed, so this is not marked purchasable."
    return 0, "Price was recorded from a direct observation. Checkout was not confirmed."


@dataclass
class ObservationIn:
    retailer_id: str
    name: str
    price_cents: int
    sku: str | None = None
    upc: str | None = None
    manufacturer: str | None = None
    model_number: str | None = None
    category: str | None = None
    list_price_cents: int | None = None
    currency: str = "CAD"
    url: str | None = None
    image_url: str | None = None
    store_external_id: str | None = None
    store_name: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    quantity: int | None = None
    availability: str | None = None
    pickup: int | None = None
    delivery: int | None = None
    online_only: int | None = None
    checkout_confirmed: bool = False
    source: str = "user_observed"
    observed_at: datetime | None = None


def record_observation(session: Session, incoming: ObservationIn, *, score: bool = True) -> dict:
    if incoming.retailer_id not in BY_ID:
        raise ValueError("Unknown retailer")
    if incoming.source not in ALLOWED_SOURCES:
        raise ValueError("Unknown price source")
    if incoming.price_cents <= 0:
        raise ValueError("Price must be greater than zero")
    if incoming.currency not in {"CAD", "USD"}:
        raise ValueError("Currency must be CAD or USD")
    name = (incoming.name or "").strip()
    if not name:
        raise ValueError("Product name is required")
    key = match_key(incoming.sku, incoming.upc)
    slot = store_identity(incoming.store_external_id, incoming.store_name, incoming.city)
    upc = _digits(incoming.upc)
    when = incoming.observed_at or utcnow()
    status, qty, verification = normalize_inventory(incoming.availability, incoming.quantity)
    can_buy, basis = purchasable_basis(incoming.source, incoming.checkout_confirmed)

    product_id = _find_or_create_product(session, incoming, upc, when)
    store_id = _find_or_create_store(session, incoming, slot) if slot else None
    offer_id = _id(incoming.retailer_id, key, slot)
    channel = "online" if incoming.online_only == 1 else ("store" if slot else "unknown")
    now_text = iso(when)

    existing_offer = session.execute(select(offers.c.id).where(offers.c.id == offer_id)).first()
    if existing_offer is None:
        session.execute(
            offers.insert().values(
                id=offer_id,
                product_id=product_id,
                retailer_id=incoming.retailer_id,
                store_id=store_id,
                match_key=key,
                store_slot=slot,
                sku=(incoming.sku or "").strip() or None,
                upc=upc,
                url=incoming.url,
                image_url=incoming.image_url,
                channel=channel,
                last_checked_at=now_text,
                created_at=now_text,
            )
        )
    else:
        session.execute(
            offers.update()
            .where(offers.c.id == offer_id)
            .values(
                url=incoming.url,
                image_url=incoming.image_url,
                channel=channel,
                last_checked_at=iso(utcnow()),
                store_id=store_id,
                sku=(incoming.sku or "").strip() or None,
                upc=upc,
            )
        )

    previous = session.execute(
        select(observations)
        .where(observations.c.offer_id == offer_id)
        .order_by(observations.c.id.desc())
        .limit(1)
    ).mappings().first()
    same_reading = previous and (
        previous["price_cents"] == incoming.price_cents
        and previous["list_price_cents"] == incoming.list_price_cents
        and previous["inventory_qty"] == qty
        and previous["inventory_status"] == status
        and previous["inventory_verification"] == verification
        and previous["purchasable"] == can_buy
        and previous["source"] == incoming.source
    )
    same_day = False
    if previous and same_reading:
        same_day = parse_time(previous["observed_at"]).date() == when.date()
    inserted = False
    if not (same_reading and same_day):
        session.execute(
            observations.insert().values(
                offer_id=offer_id,
                observed_at=now_text,
                currency=incoming.currency,
                price_cents=incoming.price_cents,
                list_price_cents=incoming.list_price_cents,
                source=incoming.source,
                purchasable=can_buy,
                purchasable_basis=basis,
                inventory_status=status,
                inventory_qty=qty,
                inventory_verification=verification,
                online_only=incoming.online_only,
                pickup_available=incoming.pickup,
                delivery_available=incoming.delivery,
            )
        )
        inserted = True

    opportunity_id = score_offer(session, offer_id) if score else None
    return {"offer_id": offer_id, "inserted": inserted, "opportunity_id": opportunity_id}


def ingest_csv(session: Session, retailer_id: str, text: str, *, source: str, score: bool) -> dict:
    parsed = parse_feed(text)
    offer_ids: list[str] = []
    written = 0
    unchanged = 0
    for row in parsed.rows:
        result = record_observation(
            session,
            ObservationIn(
                retailer_id=retailer_id,
                source=source,
                name=row["name"],
                price_cents=row["price_cents"],
                sku=row["sku"],
                upc=row["upc"],
                manufacturer=row["manufacturer"],
                model_number=row["model_number"],
                category=row["category"],
                list_price_cents=row["list_price_cents"],
                currency=row["currency"],
                url=row["url"],
                image_url=row["image_url"],
                store_external_id=row["store_external_id"],
                store_name=row["store_name"],
                city=row["city"],
                region=row["region"],
                postal_code=row["postal_code"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                quantity=row["quantity"],
                availability=row["availability"],
                pickup=row["pickup"],
                delivery=row["delivery"],
                online_only=row["online_only"],
                checkout_confirmed=row["checkout_confirmed"],
            ),
            score=score,
        )
        offer_ids.append(result["offer_id"])
        if result["inserted"]:
            written += 1
        else:
            unchanged += 1
    return {
        "written": written,
        "unchanged": unchanged,
        "errors": parsed.errors,
        "offer_ids": offer_ids,
    }


def _find_or_create_product(session: Session, incoming: ObservationIn, upc: str | None, when: datetime) -> str:
    product_id = _id("product", upc or incoming.sku or incoming.name, incoming.retailer_id if not upc else upc)
    if upc:
        found = session.execute(select(products).where(products.c.upc == upc)).mappings().first()
        if found:
            updates = {}
            if incoming.image_url and not found["image_url"]:
                updates["image_url"] = incoming.image_url
            if incoming.category and not found["category"]:
                updates["category"] = incoming.category
            if incoming.manufacturer and not found["manufacturer"]:
                updates["manufacturer"] = incoming.manufacturer
            if incoming.model_number and not found["model_number"]:
                updates["model_number"] = incoming.model_number
            if updates:
                session.execute(products.update().where(products.c.id == found["id"]).values(**updates))
            return found["id"]
    found_by_id = session.execute(select(products).where(products.c.id == product_id)).mappings().first()
    if found_by_id:
        return found_by_id["id"]
    session.execute(
        products.insert().values(
            id=product_id,
            name=incoming.name.strip(),
            manufacturer=incoming.manufacturer,
            model_number=incoming.model_number,
            upc=upc,
            category=incoming.category,
            image_url=incoming.image_url,
            created_at=iso(when),
        )
    )
    return product_id


def _find_or_create_store(session: Session, incoming: ObservationIn, slot: str) -> str:
    external = slot
    store_id = _id("store", incoming.retailer_id, external, length=20)
    found = session.execute(select(stores.c.id).where(stores.c.id == store_id)).first()
    if found:
        return store_id
    session.execute(
        stores.insert().values(
            id=store_id,
            retailer_id=incoming.retailer_id,
            external_id=external,
            name=incoming.store_name or incoming.store_external_id or f"City only: {incoming.city}",
            city=incoming.city,
            region=incoming.region,
            postal_code=incoming.postal_code,
            latitude=incoming.latitude,
            longitude=incoming.longitude,
            address=None,
        )
    )
    return store_id


def _points(session: Session, offer_id: str):
    from engine.anomaly import PricePoint

    rows = session.execute(
        select(observations)
        .where(observations.c.offer_id == offer_id)
        .order_by(observations.c.observed_at, observations.c.id)
    ).mappings().all()
    points = [
        PricePoint(
            observed_at=parse_time(row["observed_at"]),
            price_cents=row["price_cents"],
            list_price_cents=row["list_price_cents"],
        )
        for row in rows
    ]
    return rows, points


def _median(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return int(round((ordered[mid - 1] + ordered[mid]) / 2))


def score_offer(session: Session, offer_id: str) -> int | None:
    values = read_settings(session)
    offer = session.execute(select(offers).where(offers.c.id == offer_id)).mappings().first()
    if offer is None:
        return None
    rows, points = _points(session, offer_id)
    if not points:
        return None
    current_row = rows[-1]
    result = classify(points[:-1], points[-1], anomaly_config(values))
    reasons = list(result.reasons)
    confidence = result.confidence
    corroborated = 0

    peer_prices = _peer_prices(session, offer["product_id"], offer["retailer_id"], current_row["currency"])
    market = _median(peer_prices)
    if market is not None and current_row["price_cents"] <= market * 0.6 and result.classification != CLASS_NONE:
        corroborated = 1
        reasons.append(
            "Other retailers in this database show a higher recent price for the same UPC. That comparison is not a completed sale."
        )

    sibling_prices = _sibling_prices(session, offer, current_row["currency"])
    if sibling_prices and current_row["price_cents"] <= max(sibling_prices) * 0.6 and result.classification != CLASS_NONE:
        corroborated = 1
        reasons.append(
            "The same SKU is priced substantially higher at another location in this database. That is a location gap, not proof of a pricing error."
        )

    if result.classification == CLASS_ERROR:
        confidence = min(92, confidence + 7) if corroborated else min(85, confidence)

    resale = _resale_figure(session, offer, current_row["currency"])
    reasons.extend(resale["notes"])
    money = profit_math(
        current_row["price_cents"],
        resale["resale_cents"],
        values["fee_percent"],
        values["fee_fixed_cents"],
    )
    hist_pct = None if result.discount_vs_history is None else round(result.discount_vs_history * 100, 2)
    list_pct = None if result.discount_vs_list is None else round(result.discount_vs_list * 100, 2)
    discount_ok = hist_pct is not None and hist_pct >= values["min_discount_pct"]
    profit_ok = (
        money["profit_after_fees_cents"] is not None
        and money["profit_after_fees_cents"] >= values["min_profit_cents"]
    )
    return_ok = money["return_pct"] is not None and money["return_pct"] >= values["min_return_pct"]
    if values["require_resale_for_threshold"]:
        meets = int(discount_ok and profit_ok and return_ok)
    else:
        meets = int(discount_ok)
    priority = _priority(result.classification, confidence, values["critical_confidence"])
    fingerprint = f"{offer_id}:{current_row['price_cents']}:{result.classification}:{priority}"
    label = inventory_label(
        current_row["inventory_status"],
        current_row["inventory_qty"],
        current_row["inventory_verification"],
    )
    payload = {
        "offer_id": offer_id,
        "scored_at": iso(utcnow()),
        "classification": result.classification,
        "confidence": confidence,
        "priority": priority,
        "discount_vs_list_pct": list_pct,
        "discount_vs_history_pct": hist_pct,
        "baseline_cents": result.baseline_cents,
        "baseline_method": result.baseline_method,
        "history_count": result.history_count,
        "history_span_days": result.history_span_days,
        "sudden_collapse": int(result.sudden_collapse),
        "clearance_trend": int(result.clearance_trend),
        "penny_candidate": int(result.penny_candidate),
        "reasons": json.dumps(reasons),
        "price_cents": current_row["price_cents"],
        "list_price_cents": current_row["list_price_cents"],
        "currency": current_row["currency"],
        "purchasable": current_row["purchasable"],
        "purchasable_basis": current_row["purchasable_basis"],
        "inventory_status": current_row["inventory_status"],
        "inventory_qty": current_row["inventory_qty"],
        "inventory_label": label,
        "estimated_market_cents": market,
        "estimated_resale_cents": resale["resale_cents"],
        "asking_median_cents": resale["asking_cents"],
        "resale_basis": resale["basis"],
        "resale_is_completed_sale": resale["completed"],
        "resale_sample_size": resale["sample_size"],
        "gross_profit_cents": money["gross_profit_cents"],
        "fee_cents": money["fee_cents"],
        "profit_after_fees_cents": money["profit_after_fees_cents"],
        "margin_pct": money["margin_pct"],
        "return_pct": money["return_pct"],
        "meets_thresholds": meets,
        "fingerprint": fingerprint,
        "corroborated": corroborated,
    }
    latest = session.execute(
        select(
            opportunities.c.id,
            opportunities.c.fingerprint,
            opportunities.c.profit_after_fees_cents,
            opportunities.c.confidence,
            opportunities.c.estimated_resale_cents,
        )
        .where(opportunities.c.offer_id == offer_id)
        .order_by(opportunities.c.id.desc())
        .limit(1)
    ).mappings().first()
    if latest and latest["fingerprint"] == fingerprint and latest["profit_after_fees_cents"] == money["profit_after_fees_cents"] and latest["confidence"] == confidence and latest["estimated_resale_cents"] == resale["resale_cents"]:
        return latest["id"]
    inserted = session.execute(opportunities.insert().values(**payload))
    return int(inserted.inserted_primary_key[0])


def _priority(classification: str, confidence: int, critical_confidence: int) -> str:
    if classification == CLASS_NONE:
        return "none"
    if classification == CLASS_ERROR:
        return "critical" if confidence >= critical_confidence else "high"
    if classification == "exceptional_clearance":
        return "high"
    if classification == "significant_clearance":
        return "medium"
    return "low"


def _peer_prices(session: Session, product_id: str, retailer_id: str, currency: str) -> list[int]:
    others = session.execute(
        select(offers.c.id).where(
            and_(offers.c.product_id == product_id, offers.c.retailer_id != retailer_id)
        )
    ).all()
    prices = []
    for (offer_id,) in others:
        row = session.execute(
            select(observations.c.price_cents, observations.c.currency)
            .where(observations.c.offer_id == offer_id)
            .order_by(observations.c.id.desc())
            .limit(1)
        ).first()
        if row and row.currency == currency:
            prices.append(row.price_cents)
    return prices


def _sibling_prices(session: Session, offer, currency: str) -> list[int]:
    others = session.execute(
        select(offers.c.id).where(
            and_(
                offers.c.retailer_id == offer["retailer_id"],
                offers.c.match_key == offer["match_key"],
                offers.c.id != offer["id"],
            )
        )
    ).all()
    prices = []
    for (offer_id,) in others:
        row = session.execute(
            select(observations.c.price_cents, observations.c.currency)
            .where(observations.c.offer_id == offer_id)
            .order_by(observations.c.id.desc())
            .limit(1)
        ).first()
        if row and row.currency == currency:
            prices.append(row.price_cents)
    return prices


def _resale_figure(session: Session, offer, currency: str) -> dict:
    return _resale_from_rows(load_comps(session, offer), currency)


def _resale_from_rows(rows, currency: str) -> dict:
    same = [row for row in rows if row["currency"] == currency]
    other = [row for row in rows if row["currency"] != currency]
    notes = []
    if other:
        notes.append("Resale comps in a different currency were left out. No exchange rate was assumed.")
    completed = [row["price_cents"] for row in same if row["completed_sale"]]
    asking = [row["price_cents"] for row in same if not row["completed_sale"] and row["source"] == "ebay_asking"]
    estimates = [row["price_cents"] for row in same if not row["completed_sale"] and row["source"] == "user_estimate"]
    asking_median = _median(asking)
    if completed:
        return {
            "resale_cents": _median(completed),
            "asking_cents": asking_median,
            "basis": "imported_completed_sale",
            "completed": 1,
            "sample_size": len(completed),
            "notes": notes + [f"Resale uses {len(completed)} imported completed sale(s), not a live listing."],
        }
    if len(asking) >= 3 and asking_median is not None:
        return {
            "resale_cents": asking_median,
            "asking_cents": asking_median,
            "basis": "ebay_asking",
            "completed": 0,
            "sample_size": len(asking),
            "notes": notes + [f"Resale uses the median of {len(asking)} active eBay asking prices. These are not completed sales."],
        }
    if estimates:
        return {
            "resale_cents": _median(estimates),
            "asking_cents": asking_median,
            "basis": "user_estimate",
            "completed": 0,
            "sample_size": len(estimates),
            "notes": notes + ["Resale uses a figure you entered. It is not a completed sale."],
        }
    if asking:
        notes.append(
            f"{len(asking)} eBay asking price(s) are on file. At least 3 are required before they are used as a resale estimate."
        )
    return {
        "resale_cents": None,
        "asking_cents": asking_median,
        "basis": "none",
        "completed": 0,
        "sample_size": len(asking),
        "notes": notes,
    }


def load_comps(session: Session, offer) -> list:
    product = session.execute(
        select(products.c.upc, products.c.id).where(products.c.id == offer["product_id"])
    ).mappings().first()
    if product is None:
        return []
    if product["upc"]:
        query = select(resale_comps).where(
            or_(resale_comps.c.product_id == product["id"], resale_comps.c.upc == product["upc"])
        )
    else:
        query = select(resale_comps).where(resale_comps.c.product_id == product["id"])
    return session.execute(query).mappings().all()


def deal_rows(session: Session) -> list[dict]:
    latest = (
        select(func.max(opportunities.c.id).label("id"))
        .group_by(opportunities.c.offer_id)
        .subquery()
    )
    rows = session.execute(
        select(
            opportunities,
            offers.c.sku,
            offers.c.upc,
            offers.c.url,
            offers.c.image_url,
            offers.c.channel,
            offers.c.retailer_id,
            offers.c.product_id,
            products.c.name,
            products.c.manufacturer,
            products.c.model_number,
            products.c.category,
            products.c.image_url.label("product_image"),
            retailers.c.name.label("retailer_name"),
            stores.c.name.label("store_name"),
            stores.c.city,
            stores.c.region,
            stores.c.postal_code,
            stores.c.latitude,
            stores.c.longitude,
        )
        .join(latest, latest.c.id == opportunities.c.id)
        .join(offers, offers.c.id == opportunities.c.offer_id)
        .join(products, products.c.id == offers.c.product_id)
        .join(retailers, retailers.c.id == offers.c.retailer_id)
        .outerjoin(stores, stores.c.id == offers.c.store_id)
    ).mappings().all()
    values = read_settings(session)
    now = utcnow()
    items = []
    for row in rows:
        observed = session.execute(
            select(observations.c.observed_at, observations.c.source)
            .where(observations.c.offer_id == row["offer_id"])
            .order_by(observations.c.id.desc())
            .limit(1)
        ).mappings().first()
        if observed is None:
            continue
        observed_at = parse_time(observed["observed_at"])
        item = dict(row)
        item["reasons"] = json.loads(row["reasons"] or "[]")
        item["observed_at"] = iso(observed_at)
        item["source"] = observed["source"]
        item["price_label"] = price_label(
            observed["source"],
            row["purchasable"],
            observed_at,
            values["stale_hours"],
            now,
        )
        item["classification_label"] = CLASS_LABELS.get(row["classification"], row["classification"])
        item["image_url"] = row["image_url"] or row["product_image"]
        item["resale_note"] = _resale_note(row)
        item["market_note"] = (
            "Cross-retailer median of prices already stored here. Not a sold-price average."
            if row["estimated_market_cents"] is not None
            else "No cross-retailer price is stored for this UPC."
        )
        item["in_area"] = in_area(
            lat=row["latitude"],
            lng=row["longitude"],
            city=row["city"],
            center_lat=values["geo_lat"],
            center_lng=values["geo_lng"],
            radius_km=values["geo_radius_km"],
        )
        items.append(item)
    return items


def _resale_note(row) -> str:
    if row["resale_is_completed_sale"]:
        return (
            f"Estimated from {row['resale_sample_size']} imported completed sale(s). "
            "This is not a live marketplace quote."
        )
    if row["resale_basis"] == "ebay_asking":
        return (
            f"Estimated from {row['resale_sample_size']} active eBay asking prices. "
            "Not completed sales."
        )
    if row["resale_basis"] == "user_estimate":
        return "User-supplied resale estimate. Not a completed sale."
    if row["asking_median_cents"] is not None:
        return "Asking prices are on file, but there are fewer than 3, so profit was not calculated from them."
    return "No resale estimate. Profit is unknown."


def filter_deals(items: list[dict], filters: dict) -> list[dict]:
    view = filters.get("view") or "deals"
    selected = []
    for item in items:
        if view == "errors" and item["classification"] != "potential_pricing_error":
            continue
        elif view == "clearance" and item["classification"] != "exceptional_clearance":
            continue
        elif view == "penny" and not item["penny_candidate"]:
            continue
        elif view == "resale" and item["profit_after_fees_cents"] is None:
            continue
        elif view == "deals" and (item["classification"] == "none" or item["priority"] == "none"):
            continue
        if filters.get("retailer") and item["retailer_id"] != filters["retailer"]:
            continue
        if filters.get("category") and (item["category"] or "") != filters["category"]:
            continue
        if filters.get("q"):
            haystack = " ".join(
                str(item.get(field) or "")
                for field in ("name", "sku", "upc", "manufacturer", "model_number")
            ).lower()
            if filters["q"].lower() not in haystack:
                continue
        min_discount = filters.get("min_discount")
        if min_discount is not None:
            discount = item["discount_vs_history_pct"]
            if discount is None or discount < min_discount:
                continue
        min_profit = filters.get("min_profit_cents")
        if min_profit is not None:
            profit = item["profit_after_fees_cents"]
            if profit is None or profit < min_profit:
                continue
        min_confidence = filters.get("min_confidence")
        if min_confidence is not None and item["confidence"] < min_confidence:
            continue
        inventory = filters.get("inventory") or "any"
        if inventory == "in_stock" and item["inventory_status"] != "in_stock":
            continue
        if inventory == "verified_units" and not (item["inventory_qty"] is not None and item["inventory_qty"] > 0):
            continue
        if inventory == "unverified" and item["inventory_qty"] is not None and "Unverified" not in item["inventory_label"]:
            continue
        if inventory == "out_of_stock" and item["inventory_status"] != "out_of_stock":
            continue
        geo = filters.get("geo") or "all"
        if geo == "local" and item["in_area"] is False:
            continue
        selected.append(item)
    selected.sort(
        key=lambda item: (
            PRIORITY_RANK.get(item["priority"], 9),
            -(item["profit_after_fees_cents"] or -10**12) if view == "resale" else 0,
            -item["confidence"],
            -(item["discount_vs_history_pct"] or 0),
        )
    )
    return selected


def history_for_offer(session: Session, offer_id: str) -> dict | None:
    offer = session.execute(
        select(
            offers,
            products.c.name,
            products.c.manufacturer,
            products.c.model_number,
            products.c.category,
            retailers.c.name.label("retailer_name"),
            stores.c.name.label("store_name"),
            stores.c.city,
        )
        .join(products, products.c.id == offers.c.product_id)
        .join(retailers, retailers.c.id == offers.c.retailer_id)
        .outerjoin(stores, stores.c.id == offers.c.store_id)
        .where(offers.c.id == offer_id)
    ).mappings().first()
    if offer is None:
        return None
    values = read_settings(session)
    now = utcnow()
    points = []
    for row in session.execute(
        select(observations)
        .where(observations.c.offer_id == offer_id)
        .order_by(observations.c.observed_at, observations.c.id)
    ).mappings().all():
        observed_at = parse_time(row["observed_at"])
        points.append(
            {
                "observed_at": iso(observed_at),
                "price_cents": row["price_cents"],
                "list_price_cents": row["list_price_cents"],
                "currency": row["currency"],
                "source": row["source"],
                "purchasable": row["purchasable"],
                "purchasable_basis": row["purchasable_basis"],
                "inventory_label": inventory_label(
                    row["inventory_status"], row["inventory_qty"], row["inventory_verification"]
                ),
                "price_label": price_label(
                    row["source"], row["purchasable"], observed_at, values["stale_hours"], now
                ),
            }
        )
    return {
        "offer": dict(offer),
        "points": points,
    }


def offer_histories(session: Session) -> list[dict]:
    rows = session.execute(
        select(
            offers.c.id,
            offers.c.sku,
            offers.c.upc,
            offers.c.retailer_id,
            products.c.name,
            retailers.c.name.label("retailer_name"),
        )
        .join(products, products.c.id == offers.c.product_id)
        .join(retailers, retailers.c.id == offers.c.retailer_id)
    ).mappings().all()
    histories = []
    for row in rows:
        points = session.execute(
            select(observations.c.observed_at, observations.c.price_cents, observations.c.currency)
            .where(observations.c.offer_id == row["id"])
            .order_by(observations.c.observed_at, observations.c.id)
        ).mappings().all()
        if len(points) < 2:
            continue
        histories.append(
            {
                "offer_id": row["id"],
                "name": row["name"],
                "sku": row["sku"],
                "upc": row["upc"],
                "retailer_id": row["retailer_id"],
                "retailer_name": row["retailer_name"],
                "currency": points[-1]["currency"],
                "points": [
                    {"observed_at": point["observed_at"], "price_cents": point["price_cents"]}
                    for point in points
                ],
            }
        )
    return histories


def store_inventory(session: Session) -> list[dict]:
    values = read_settings(session)
    rows = session.execute(
        select(
            offers.c.id,
            offers.c.sku,
            offers.c.upc,
            offers.c.url,
            offers.c.retailer_id,
            offers.c.channel,
            products.c.name,
            retailers.c.name.label("retailer_name"),
            stores.c.name.label("store_name"),
            stores.c.city,
            stores.c.region,
            stores.c.latitude,
            stores.c.longitude,
        )
        .join(products, products.c.id == offers.c.product_id)
        .join(retailers, retailers.c.id == offers.c.retailer_id)
        .join(stores, stores.c.id == offers.c.store_id)
    ).mappings().all()
    items = []
    for row in rows:
        latest = session.execute(
            select(observations)
            .where(observations.c.offer_id == row["id"])
            .order_by(observations.c.id.desc())
            .limit(1)
        ).mappings().first()
        if latest is None:
            continue
        item = dict(row)
        item["price_cents"] = latest["price_cents"]
        item["currency"] = latest["currency"]
        item["inventory_label"] = inventory_label(
            latest["inventory_status"], latest["inventory_qty"], latest["inventory_verification"]
        )
        item["inventory_status"] = latest["inventory_status"]
        item["inventory_qty"] = latest["inventory_qty"]
        item["purchasable"] = latest["purchasable"]
        item["purchasable_basis"] = latest["purchasable_basis"]
        item["online_only"] = latest["online_only"]
        item["pickup_available"] = latest["pickup_available"]
        item["delivery_available"] = latest["delivery_available"]
        item["observed_at"] = latest["observed_at"]
        item["in_area"] = in_area(
            lat=row["latitude"],
            lng=row["longitude"],
            city=row["city"],
            center_lat=values["geo_lat"],
            center_lng=values["geo_lng"],
            radius_km=values["geo_radius_km"],
        )
        items.append(item)
    return items


def categories(session: Session) -> list[str]:
    rows = session.execute(
        select(products.c.category).where(products.c.category.is_not(None)).distinct()
    ).all()
    return sorted({row[0] for row in rows if row[0]})


def log_run(session: Session, retailer_id: str, started: datetime, status: str, message: str, count: int) -> None:
    session.execute(
        connector_runs.insert().values(
            retailer_id=retailer_id,
            started_at=iso(started),
            finished_at=iso(utcnow()),
            status=status,
            message=message,
            observations=count,
        )
    )


def recent_runs(session: Session) -> list[dict]:
    rows = session.execute(
        select(connector_runs).order_by(connector_runs.c.id.desc()).limit(40)
    ).mappings().all()
    return [dict(row) for row in rows]


def add_watch(session: Session, retailer_id: str, sku: str | None, upc: str | None, name: str | None, note: str | None) -> int:
    if retailer_id not in BY_ID:
        raise ValueError("Unknown retailer")
    if not (sku or upc or name):
        raise ValueError("Add a SKU, UPC, or name")
    result = session.execute(
        watchlist.insert().values(
            retailer_id=retailer_id,
            sku=(sku or "").strip() or None,
            upc=_digits(upc),
            name=(name or "").strip() or None,
            note=(note or "").strip() or None,
            created_at=iso(utcnow()),
        )
    )
    return int(result.inserted_primary_key[0])


def list_watch(session: Session) -> list[dict]:
    rows = session.execute(select(watchlist).order_by(watchlist.c.id.desc())).mappings().all()
    return [dict(row) for row in rows]


def add_comp(
    session: Session,
    *,
    upc: str | None,
    price_cents: int,
    currency: str,
    source: str,
    completed_sale: bool,
    title: str | None,
    url: str | None,
    note: str | None,
) -> int:
    if price_cents <= 0:
        raise ValueError("Price must be greater than zero")
    if currency not in {"CAD", "USD"}:
        raise ValueError("Currency must be CAD or USD")
    if source not in {"user_estimate", "imported_sale", "ebay_asking"}:
        raise ValueError("Unknown resale source")
    if source == "imported_sale" and not completed_sale:
        completed_sale = True
    if source == "user_estimate":
        completed_sale = False
    digits = _digits(upc)
    if not digits:
        raise ValueError("A UPC is required so the comp can attach to a product")
    product = session.execute(select(products.c.id).where(products.c.upc == digits)).first()
    result = session.execute(
        resale_comps.insert().values(
            product_id=product[0] if product else None,
            upc=digits,
            source="imported_sale" if source == "imported_sale" else source,
            title=title,
            url=url,
            price_cents=price_cents,
            currency=currency,
            completed_sale=1 if completed_sale or source == "imported_sale" else 0,
            observed_at=iso(utcnow()),
            note=note,
        )
    )
    if product:
        offer_ids = session.execute(select(offers.c.id).where(offers.c.product_id == product[0])).all()
        for (offer_id,) in offer_ids:
            score_offer(session, offer_id)
    return int(result.inserted_primary_key[0])
