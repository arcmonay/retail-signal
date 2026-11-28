from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def dollars_to_cents(value: str) -> int:
    cleaned = value.strip().replace("$", "").replace(",", "").replace(" ", "")
    if not cleaned:
        raise ValueError("Price is empty")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Price is not a number: {value}") from exc
    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return cents


def format_money(cents: int | None, currency: str = "CAD") -> str:
    if cents is None:
        return "Unknown"
    sign = "-" if cents < 0 else ""
    absolute = abs(int(cents))
    return f"{sign}${absolute // 100:,}.{absolute % 100:02d} {currency}"


def profit_math(
    purchase_cents: int,
    resale_cents: int | None,
    fee_percent: float,
    fee_fixed_cents: int,
) -> dict:
    if resale_cents is None:
        return {
            "gross_profit_cents": None,
            "fee_cents": None,
            "profit_after_fees_cents": None,
            "margin_pct": None,
            "return_pct": None,
        }
    fee = int(round(resale_cents * (fee_percent / 100))) + int(fee_fixed_cents)
    gross = resale_cents - purchase_cents
    net = resale_cents - fee - purchase_cents
    margin = (net / resale_cents) * 100 if resale_cents else None
    ret = (net / purchase_cents) * 100 if purchase_cents else None
    return {
        "gross_profit_cents": gross,
        "fee_cents": fee,
        "profit_after_fees_cents": net,
        "margin_pct": margin,
        "return_pct": ret,
    }
