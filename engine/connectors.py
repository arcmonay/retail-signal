import base64
import os
import time
from pathlib import Path

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from engine.db import ROOT, offers, products, resale_comps, watchlist
from engine.service import ObservationIn, ingest_csv, iso, record_observation, utcnow

EBAY_SEARCH_CAP = 20
BESTBUY_CAP = 50


def feed_file() -> Path:
    raw = os.environ.get("HOMEDEPOT_CA_FEED_PATH", "data/feeds/homedepot-ca.csv")
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    allowed = (ROOT / "data" / "feeds").resolve()
    if path != allowed and allowed not in path.parents:
        raise ValueError("Feed path must stay inside data/feeds")
    return path


def homedepot_status() -> dict:
    try:
        path = feed_file()
    except ValueError as exc:
        return {"state": "error", "detail": str(exc)}
    if not path.exists():
        return {
            "state": "feed_missing",
            "detail": f"No licensed feed at {path.name}. Home Depot Canada is not polled from the website.",
        }
    return {"state": "ready", "detail": f"Licensed feed file {path.name} is present."}


def collect_homedepot(session: Session) -> tuple[str, str, int, list[str]]:
    path = feed_file()
    if not path.exists():
        return (
            "feed_missing",
            "Home Depot Canada has no licensed feed file yet. The website is not scraped.",
            0,
            [],
        )
    text = path.read_text(encoding="utf-8-sig")
    result = ingest_csv(session, "homedepot_ca", text, source="licensed_feed", score=False)
    message = (
        f"Read {path.name}: {result['written']} new prices, "
        f"{result['unchanged']} unchanged, {len(result['errors'])} row errors."
    )
    return "ok", message, result["written"], result["offer_ids"]


def bestbuy_status() -> dict:
    if not os.environ.get("BESTBUY_API_KEY"):
        return {
            "state": "needs_credentials",
            "detail": "BESTBUY_API_KEY is not set. This connector is bestbuy.com only, not Best Buy Canada.",
        }
    return {"state": "ready", "detail": "Best Buy US watchlist lookup is configured."}


def collect_bestbuy(session: Session) -> tuple[str, str, int, list[str]]:
    key = os.environ.get("BESTBUY_API_KEY", "")
    if not key:
        return "needs_credentials", "Best Buy US API key is not set.", 0, []
    rows = session.execute(
        select(watchlist).where(watchlist.c.retailer_id == "bestbuy_us")
    ).mappings().all()
    if not rows:
        return "ok", "Best Buy US has no watchlist SKUs.", 0, []
    written_ids: list[str] = []
    written = 0
    errors = 0
    for row in rows[:BESTBUY_CAP]:
        sku = (row["sku"] or "").strip()
        if not sku.isdigit():
            errors += 1
            continue
        try:
            response = httpx.get(
                f"https://api.bestbuy.com/v1/products/{sku}.json",
                params={
                    "show": "sku,name,salePrice,regularPrice,url,image,manufacturer,modelNumber,upc,onlineAvailability",
                    "apiKey": key,
                },
                timeout=20,
            )
        except httpx.HTTPError:
            return "error", "Best Buy API could not be reached.", written, written_ids
        if response.status_code in {401, 403}:
            return "error", "Best Buy API rejected the key.", written, written_ids
        if response.status_code == 404:
            errors += 1
            continue
        if response.status_code >= 300:
            errors += 1
            continue
        body = response.json()
        sale = body.get("salePrice")
        if sale is None:
            errors += 1
            continue
        price_cents = int(round(float(sale) * 100))
        regular = body.get("regularPrice")
        list_cents = int(round(float(regular) * 100)) if regular else None
        online = body.get("onlineAvailability")
        availability = None
        if online is True:
            availability = "in_stock"
        elif online is False:
            availability = "out_of_stock"
        result = record_observation(
            session,
            ObservationIn(
                retailer_id="bestbuy_us",
                name=body.get("name") or f"Best Buy {sku}",
                price_cents=price_cents,
                sku=str(body.get("sku") or sku),
                upc=body.get("upc"),
                manufacturer=body.get("manufacturer"),
                model_number=body.get("modelNumber"),
                list_price_cents=list_cents,
                currency="USD",
                url=body.get("url"),
                image_url=body.get("image"),
                availability=availability,
                online_only=1,
                source="official_api",
                checkout_confirmed=False,
            ),
            score=False,
        )
        written_ids.append(result["offer_id"])
        if result["inserted"]:
            written += 1
        time.sleep(0.2)
    return "ok", f"Best Buy US checked {min(len(rows), BESTBUY_CAP)} SKUs, {written} new prices, {errors} misses.", written, written_ids


def ebay_status() -> dict:
    if not (os.environ.get("EBAY_CLIENT_ID") and os.environ.get("EBAY_CLIENT_SECRET")):
        return {
            "state": "needs_credentials",
            "detail": "eBay keys are not set. Completed sales are not collected. Asking prices stay off.",
        }
    return {
        "state": "ready",
        "detail": "eBay Browse API will store active asking prices only. Those are not completed sales.",
    }


def refresh_ebay(session: Session) -> tuple[str, list[str]]:
    client_id = os.environ.get("EBAY_CLIENT_ID", "")
    secret = os.environ.get("EBAY_CLIENT_SECRET", "")
    if not client_id or not secret:
        return "eBay keys are not set. No asking prices were requested.", []
    upcs = [
        row[0]
        for row in session.execute(
            select(products.c.upc).where(products.c.upc.is_not(None)).distinct().limit(EBAY_SEARCH_CAP)
        ).all()
        if row[0]
    ]
    if not upcs:
        return "No UPCs are stored yet, so eBay was not queried.", []
    try:
        token = _ebay_token(client_id, secret)
    except httpx.HTTPError:
        return "eBay login could not be reached.", []
    except ValueError as exc:
        return str(exc), []
    marketplace = os.environ.get("EBAY_MARKETPLACE", "EBAY_CA")
    rescored: list[str] = []
    updated = 0
    for upc in upcs:
        try:
            response = httpx.get(
                "https://api.ebay.com/buy/browse/v1/item_summary/search",
                params={"gtin": upc, "limit": "20"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-EBAY-C-MARKETPLACE-ID": marketplace,
                },
                timeout=20,
            )
        except httpx.HTTPError:
            continue
        if response.status_code >= 300:
            continue
        summaries = response.json().get("itemSummaries") or []
        session.execute(
            delete(resale_comps).where(
                resale_comps.c.upc == upc,
                resale_comps.c.source == "ebay_asking",
            )
        )
        product = session.execute(select(products.c.id).where(products.c.upc == upc)).first()
        for item in summaries:
            price = (item.get("price") or {}).get("value")
            currency = (item.get("price") or {}).get("currency")
            if price is None or currency not in {"CAD", "USD"}:
                continue
            session.execute(
                resale_comps.insert().values(
                    product_id=product[0] if product else None,
                    upc=upc,
                    source="ebay_asking",
                    title=(item.get("title") or "")[:180],
                    url=item.get("itemWebUrl"),
                    price_cents=int(round(float(price) * 100)),
                    currency=currency,
                    completed_sale=0,
                    observed_at=iso(utcnow()),
                    note="Active asking price. Not a completed sale.",
                )
            )
        if product:
            for (offer_id,) in session.execute(select(offers.c.id).where(offers.c.product_id == product[0])).all():
                rescored.append(offer_id)
        updated += 1
        time.sleep(0.25)
    return f"Updated eBay asking prices for {updated} UPCs. These are not completed sales.", rescored


def _ebay_token(client_id: str, secret: str) -> str:
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    response = httpx.post(
        "https://api.ebay.com/identity/v1/oauth2/token",
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "client_credentials",
            "scope": "https://api.ebay.com/oauth/api_scope",
        },
        timeout=20,
    )
    if response.status_code >= 300:
        raise ValueError("eBay rejected the application keys.")
    token = response.json().get("access_token")
    if not token:
        raise ValueError("eBay did not return an access token.")
    return token
