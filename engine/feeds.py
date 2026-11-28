import csv
import io
from dataclasses import dataclass

from engine.money import dollars_to_cents


@dataclass
class ParsedFeed:
    rows: list[dict]
    errors: list[dict]


def _blank(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def parse_tri(value: str | None) -> int | None:
    text = (_blank(value) or "").lower()
    if not text:
        return None
    if text in {"1", "y", "yes", "true"}:
        return 1
    if text in {"0", "n", "no", "false"}:
        return 0
    return None


def parse_quantity(value: str | None) -> int | None:
    text = _blank(value)
    if text is None:
        return None
    if text.lower() in {"unknown", "n/a", "na"}:
        return None
    number = float(text)
    if not number.is_integer():
        raise ValueError("Quantity must be a whole number")
    return int(number)


def parse_coord(value: str | None) -> float | None:
    text = _blank(value)
    if text is None:
        return None
    return float(text)


def parse_feed(text: str) -> ParsedFeed:
    stream = io.StringIO(text.lstrip("\ufeff"))
    reader = csv.DictReader(stream)
    if not reader.fieldnames:
        return ParsedFeed(rows=[], errors=[{"line": 1, "message": "The feed has no header row."}])
    fields = {name.strip().lower(): name for name in reader.fieldnames if name}
    required = {"name", "price"}
    missing = required - set(fields)
    if missing:
        return ParsedFeed(
            rows=[],
            errors=[{"line": 1, "message": f"Missing columns: {', '.join(sorted(missing))}"}],
        )

    def cell(row: dict, column: str) -> str | None:
        source = fields.get(column)
        if not source:
            return None
        return _blank(row.get(source))

    rows: list[dict] = []
    errors: list[dict] = []
    for index, raw in enumerate(reader, start=2):
        if not any(_blank(value) for value in raw.values()):
            continue
        try:
            price = dollars_to_cents(cell(raw, "price") or "")
            if price <= 0:
                raise ValueError("Price must be greater than zero")
            list_raw = cell(raw, "list_price")
            list_price = dollars_to_cents(list_raw) if list_raw else None
            if list_price is not None and list_price <= 0:
                list_price = None
            name = cell(raw, "name")
            sku = cell(raw, "sku")
            upc = cell(raw, "upc")
            if not name:
                raise ValueError("Product name is required")
            if not sku and not upc:
                raise ValueError("Each row needs a SKU or a UPC")
            currency = (cell(raw, "currency") or "CAD").upper()
            if currency not in {"CAD", "USD"}:
                raise ValueError("Currency must be CAD or USD")
            rows.append(
                {
                    "line": index,
                    "name": name,
                    "sku": sku,
                    "upc": upc,
                    "manufacturer": cell(raw, "brand") or cell(raw, "manufacturer"),
                    "model_number": cell(raw, "model") or cell(raw, "model_number"),
                    "category": cell(raw, "category"),
                    "price_cents": price,
                    "list_price_cents": list_price,
                    "currency": currency,
                    "url": cell(raw, "url"),
                    "image_url": cell(raw, "image") or cell(raw, "image_url"),
                    "store_external_id": cell(raw, "store_id"),
                    "store_name": cell(raw, "store_name"),
                    "city": cell(raw, "city"),
                    "region": cell(raw, "region"),
                    "postal_code": cell(raw, "postal_code"),
                    "latitude": parse_coord(cell(raw, "latitude")),
                    "longitude": parse_coord(cell(raw, "longitude")),
                    "quantity": parse_quantity(cell(raw, "quantity")),
                    "availability": cell(raw, "availability"),
                    "pickup": parse_tri(cell(raw, "pickup")),
                    "delivery": parse_tri(cell(raw, "delivery")),
                    "online_only": parse_tri(cell(raw, "online_only")),
                    "checkout_confirmed": parse_tri(cell(raw, "checkout_confirmed")) == 1,
                }
            )
        except ValueError as exc:
            errors.append({"line": index, "message": str(exc)})
    return ParsedFeed(rows=rows, errors=errors)
