import json
import os
import smtplib
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.catalog import CLASS_LABELS, PRIORITY_RANK
from engine.db import alerts, offers, opportunities, products, retailers, stores
from engine.money import format_money
from engine.service import iso, utcnow
from engine.settings import read_settings


def dispatch(session: Session, opportunity_ids: list[int]) -> dict:
    values = read_settings(session)
    counts = {"delivered": 0, "skipped_duplicate": 0, "skipped_unconfigured": 0, "failed": 0}
    for opportunity_id in opportunity_ids:
        payload = _payload(session, opportunity_id)
        if payload is None or payload["priority"] == "none":
            continue
        text = _message(payload)
        channels = [("dashboard", values["dashboard_min_priority"])]
        if _meets(payload["priority"], values["external_min_priority"]):
            channels.extend(
                [
                    ("telegram", values["external_min_priority"]),
                    ("discord", values["external_min_priority"]),
                    ("email", values["external_min_priority"]),
                ]
            )
        for channel, minimum in channels:
            if not _meets(payload["priority"], minimum):
                continue
            if _already_sent(session, payload["fingerprint"], channel):
                counts["skipped_duplicate"] += 1
                continue
            status, detail = _send(channel, payload, text)
            if status == "skipped_unconfigured":
                counts["skipped_unconfigured"] += 1
                continue
            _store(session, payload, channel, status, detail, text)
            counts[status] = counts.get(status, 0) + 1
    return counts


def _meets(priority: str, minimum: str) -> bool:
    return PRIORITY_RANK.get(priority, 9) <= PRIORITY_RANK.get(minimum, 9)


def _already_sent(session: Session, fingerprint: str, channel: str) -> bool:
    row = session.execute(
        select(alerts.c.id).where(
            alerts.c.fingerprint == fingerprint,
            alerts.c.channel == channel,
            alerts.c.status.in_(("delivered", "pending")),
        )
    ).first()
    return row is not None


def _store(session, payload, channel, status, detail, text) -> None:
    session.execute(
        alerts.insert().values(
            offer_id=payload["offer_id"],
            opportunity_id=payload["id"],
            fingerprint=payload["fingerprint"],
            channel=channel,
            priority=payload["priority"],
            status=status,
            created_at=iso(utcnow()),
            detail=detail,
            seen=0,
            payload=json.dumps({**payload, "text": text}),
        )
    )


def _payload(session: Session, opportunity_id: int) -> dict | None:
    row = session.execute(
        select(
            opportunities,
            offers.c.sku,
            offers.c.upc,
            offers.c.url,
            offers.c.image_url,
            products.c.name,
            products.c.image_url.label("product_image"),
            retailers.c.name.label("retailer_name"),
            stores.c.name.label("store_name"),
            stores.c.city,
        )
        .join(offers, offers.c.id == opportunities.c.offer_id)
        .join(products, products.c.id == offers.c.product_id)
        .join(retailers, retailers.c.id == offers.c.retailer_id)
        .outerjoin(stores, stores.c.id == offers.c.store_id)
        .where(opportunities.c.id == opportunity_id)
    ).mappings().first()
    if row is None:
        return None
    payload = dict(row)
    payload["reasons"] = json.loads(row["reasons"] or "[]")
    payload["image_url"] = row["image_url"] or row["product_image"]
    payload["classification_label"] = CLASS_LABELS.get(row["classification"], row["classification"])
    return payload


def _message(payload: dict) -> str:
    currency = payload["currency"]
    location = payload["store_name"] or "Location not provided"
    if payload["city"]:
        location = f"{location}, {payload['city']}"
    lines = [
        f"{payload['priority'].upper()}: {payload['classification_label']}",
        payload["name"],
        f"Retailer: {payload['retailer_name']}",
        f"List price: {format_money(payload['list_price_cents'], currency)}",
        f"Current price: {format_money(payload['price_cents'], currency)}",
        f"Discount vs history: {_pct(payload['discount_vs_history_pct'])}",
        f"Discount vs list: {_pct(payload['discount_vs_list_pct'])}",
        f"Store: {location}",
        f"Inventory: {payload['inventory_label']}",
        f"SKU: {payload['sku'] or 'Unknown'}",
        f"UPC: {payload['upc'] or 'Unknown'}",
        f"Link: {payload['url'] or 'No link stored'}",
        f"Estimated resale: {format_money(payload['estimated_resale_cents'], currency)}",
        f"Completed sales: {'yes' if payload['resale_is_completed_sale'] else 'no'}",
        f"Estimated profit after fees: {format_money(payload['profit_after_fees_cents'], currency)}",
        f"Confidence: {payload['confidence']}/100",
        f"Purchasable: {'yes' if payload['purchasable'] else 'not confirmed'}",
        payload["purchasable_basis"],
    ]
    if payload["classification"] in {"potential_pricing_error", "unverified_anomaly"}:
        lines.append("This is not a confirmed pricing error.")
    return "\n".join(lines)


def _pct(value) -> str:
    if value is None:
        return "Unknown"
    return f"{value:.1f}%"


def _send(channel: str, payload: dict, text: str) -> tuple[str, str]:
    if channel == "dashboard":
        return "delivered", "Shown in the dashboard."
    if channel == "telegram":
        return _telegram(payload, text)
    if channel == "discord":
        return _discord(payload, text)
    if channel == "email":
        return _email(payload, text)
    return "failed", "Unknown channel"


def _telegram(payload: dict, text: str) -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        return "skipped_unconfigured", "Telegram is not configured."
    image = payload.get("image_url") or ""
    try:
        if image.startswith("https://"):
            response = httpx.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={"chat_id": chat, "photo": image, "caption": text[:1000]},
                timeout=20,
            )
            if response.status_code < 300:
                return "delivered", "Sent with image."
        response = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat, "text": text[:4000]},
            timeout=20,
        )
        if response.status_code >= 300:
            return "failed", "Telegram rejected the message."
        return "delivered", "Sent."
    except httpx.HTTPError:
        return "failed", "Telegram could not be reached."


def _discord(payload: dict, text: str) -> tuple[str, str]:
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not url:
        return "skipped_unconfigured", "Discord is not configured."
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"discord.com", "discordapp.com"}:
        return "failed", "Discord webhook host was rejected."
    if not parsed.path.startswith("/api/webhooks/"):
        return "failed", "Discord webhook path was rejected."
    colors = {"critical": 0x8E2F2A, "high": 0x8A5A12, "medium": 0x1F6A4A, "low": 0x3D5270}
    embed = {
        "title": f"{payload['priority'].upper()}: {payload['classification_label']}",
        "description": text[:4000],
        "color": colors.get(payload["priority"], 0x333333),
    }
    if (payload.get("image_url") or "").startswith("https://"):
        embed["thumbnail"] = {"url": payload["image_url"]}
    try:
        response = httpx.post(url, json={"embeds": [embed]}, timeout=20)
    except httpx.HTTPError:
        return "failed", "Discord could not be reached."
    if response.status_code >= 300:
        return "failed", "Discord rejected the message."
    return "delivered", "Sent."


def _email(payload: dict, text: str) -> tuple[str, str]:
    host = os.environ.get("SMTP_HOST", "")
    recipient = os.environ.get("ALERT_EMAIL_TO", "")
    sender = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or ""
    if not host or not recipient or not sender:
        return "skipped_unconfigured", "Email is not configured."
    message = EmailMessage()
    message["Subject"] = f"Retail Signal {payload['priority']}: {payload['name'][:80]}"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(text)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls()
            user = os.environ.get("SMTP_USER")
            password = os.environ.get("SMTP_PASSWORD")
            if user and password:
                smtp.login(user, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        return "failed", "Email could not be sent."
    return "delivered", "Sent."
