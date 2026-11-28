import os
from pathlib import Path

from sqlalchemy import (
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from engine.catalog import RETAILERS

ROOT = Path(__file__).resolve().parents[1]
metadata = MetaData()

retailers = Table(
    "retailers",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("country", String, nullable=False),
    Column("role", String, nullable=False),
    Column("collection", String, nullable=False),
    Column("limitation", Text, nullable=False),
)

stores = Table(
    "stores",
    metadata,
    Column("id", String, primary_key=True),
    Column("retailer_id", String, ForeignKey("retailers.id"), nullable=False),
    Column("external_id", String, nullable=False),
    Column("name", String, nullable=False),
    Column("city", String),
    Column("region", String),
    Column("postal_code", String),
    Column("latitude", Float),
    Column("longitude", Float),
    Column("address", String),
    UniqueConstraint("retailer_id", "external_id", name="uq_store"),
)

products = Table(
    "products",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("manufacturer", String),
    Column("model_number", String),
    Column("upc", String),
    Column("category", String),
    Column("image_url", String),
    Column("created_at", String, nullable=False),
)

offers = Table(
    "offers",
    metadata,
    Column("id", String, primary_key=True),
    Column("product_id", String, ForeignKey("products.id"), nullable=False),
    Column("retailer_id", String, ForeignKey("retailers.id"), nullable=False),
    Column("store_id", String, ForeignKey("stores.id")),
    Column("match_key", String, nullable=False),
    Column("store_slot", String, nullable=False, default=""),
    Column("sku", String),
    Column("upc", String),
    Column("url", String),
    Column("image_url", String),
    Column("channel", String, nullable=False),
    Column("last_checked_at", String),
    Column("created_at", String, nullable=False),
    UniqueConstraint("retailer_id", "match_key", "store_slot", name="uq_offer"),
)

observations = Table(
    "observations",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("offer_id", String, ForeignKey("offers.id"), nullable=False),
    Column("observed_at", String, nullable=False),
    Column("currency", String, nullable=False),
    Column("price_cents", Integer, nullable=False),
    Column("list_price_cents", Integer),
    Column("source", String, nullable=False),
    Column("purchasable", Integer, nullable=False, default=0),
    Column("purchasable_basis", Text, nullable=False),
    Column("inventory_status", String, nullable=False),
    Column("inventory_qty", Integer),
    Column("inventory_verification", String, nullable=False),
    Column("online_only", Integer),
    Column("pickup_available", Integer),
    Column("delivery_available", Integer),
    Index("ix_obs_offer_time", "offer_id", "observed_at"),
)

opportunities = Table(
    "opportunities",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("offer_id", String, ForeignKey("offers.id"), nullable=False),
    Column("scored_at", String, nullable=False),
    Column("classification", String, nullable=False),
    Column("confidence", Integer, nullable=False),
    Column("priority", String, nullable=False),
    Column("discount_vs_list_pct", Float),
    Column("discount_vs_history_pct", Float),
    Column("baseline_cents", Integer),
    Column("baseline_method", String, nullable=False),
    Column("history_count", Integer, nullable=False),
    Column("history_span_days", Float),
    Column("sudden_collapse", Integer, nullable=False, default=0),
    Column("clearance_trend", Integer, nullable=False, default=0),
    Column("penny_candidate", Integer, nullable=False, default=0),
    Column("reasons", Text, nullable=False),
    Column("price_cents", Integer, nullable=False),
    Column("list_price_cents", Integer),
    Column("currency", String, nullable=False),
    Column("purchasable", Integer, nullable=False, default=0),
    Column("purchasable_basis", Text, nullable=False),
    Column("inventory_status", String, nullable=False),
    Column("inventory_qty", Integer),
    Column("inventory_label", String, nullable=False),
    Column("estimated_market_cents", Integer),
    Column("estimated_resale_cents", Integer),
    Column("asking_median_cents", Integer),
    Column("resale_basis", String, nullable=False),
    Column("resale_is_completed_sale", Integer, nullable=False, default=0),
    Column("resale_sample_size", Integer, nullable=False, default=0),
    Column("gross_profit_cents", Integer),
    Column("fee_cents", Integer),
    Column("profit_after_fees_cents", Integer),
    Column("margin_pct", Float),
    Column("return_pct", Float),
    Column("meets_thresholds", Integer, nullable=False, default=0),
    Column("fingerprint", String, nullable=False),
    Column("corroborated", Integer, nullable=False, default=0),
    Index("ix_opp_offer", "offer_id", "id"),
)

alerts = Table(
    "alerts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("offer_id", String, nullable=False),
    Column("opportunity_id", Integer),
    Column("fingerprint", String, nullable=False),
    Column("channel", String, nullable=False),
    Column("priority", String, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("detail", Text),
    Column("seen", Integer, nullable=False, default=0),
    Column("payload", Text, nullable=False),
    Index("ix_alert_fp", "fingerprint", "channel"),
)

watchlist = Table(
    "watchlist",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("retailer_id", String, ForeignKey("retailers.id"), nullable=False),
    Column("sku", String),
    Column("upc", String),
    Column("name", String),
    Column("note", String),
    Column("created_at", String, nullable=False),
)

resale_comps = Table(
    "resale_comps",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("product_id", String, ForeignKey("products.id")),
    Column("upc", String),
    Column("source", String, nullable=False),
    Column("title", String),
    Column("url", String),
    Column("price_cents", Integer, nullable=False),
    Column("currency", String, nullable=False),
    Column("completed_sale", Integer, nullable=False, default=0),
    Column("observed_at", String, nullable=False),
    Column("note", String),
    Index("ix_comp_upc", "upc", "completed_sale"),
)

settings = Table(
    "settings",
    metadata,
    Column("key", String, primary_key=True),
    Column("value", String, nullable=False),
)

connector_runs = Table(
    "connector_runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("retailer_id", String, nullable=False),
    Column("started_at", String, nullable=False),
    Column("finished_at", String, nullable=False),
    Column("status", String, nullable=False),
    Column("message", Text, nullable=False),
    Column("observations", Integer, nullable=False, default=0),
)

_engine: Engine | None = None


def default_sqlite_url() -> str:
    path = ROOT / "data" / "retail-signal.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + path.as_posix()


def make_engine(url: str | None = None) -> Engine:
    target = url or os.environ.get("DATABASE_URL") or default_sqlite_url()
    if target.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if target in {"sqlite://", "sqlite:///:memory:"}:
            kwargs["poolclass"] = StaticPool
            target = "sqlite://"
        engine = create_engine(target, **kwargs)

        @event.listens_for(engine, "connect")
        def _sqlite(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return engine
    return create_engine(target, pool_pre_ping=True)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def reset_engine(url: str | None = None) -> Engine:
    global _engine
    if _engine is not None:
        _engine.dispose()
    if url is not None:
        os.environ["DATABASE_URL"] = url
    _engine = make_engine(url)
    init_db(_engine)
    return _engine


def init_db(engine: Engine | None = None) -> Engine:
    engine = engine or get_engine()
    metadata.create_all(engine)
    with engine.begin() as connection:
        for spec in RETAILERS:
            existing = connection.execute(
                select(retailers.c.id).where(retailers.c.id == spec.id)
            ).first()
            values = {
                "name": spec.name,
                "country": spec.country,
                "role": spec.role,
                "collection": spec.collection,
                "limitation": spec.limitation,
            }
            if existing:
                connection.execute(
                    retailers.update().where(retailers.c.id == spec.id).values(**values)
                )
            else:
                connection.execute(retailers.insert().values(id=spec.id, **values))
    return engine
