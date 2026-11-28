"""Retailer registry.

Collection modes describe the only path this project will use.
There is no scraper, no browser impersonation, and no call to a
retailer's private storefront API.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class RetailerSpec:
    id: str
    name: str
    country: str
    role: str  # purchase | resale
    collection: str  # licensed_feed | official_api | resale_api | unavailable
    limitation: str


RETAILERS: tuple[RetailerSpec, ...] = (
    RetailerSpec(
        id="homedepot_ca",
        name="Home Depot Canada",
        country="CA",
        role="purchase",
        collection="licensed_feed",
        limitation=(
            "homedepot.ca robots.txt disallows product pages, site search, and the "
            "commerce product-export services. Home Depot Canada does not publish an "
            "open pricing API. The permitted machine-readable path is a product feed "
            "from its Commission Junction affiliate program, and only if your agreement "
            "allows this use. Put that file at data/feeds/homedepot-ca.csv. "
            "Feed prices are not treated as checkout-confirmed. You can also record a "
            "price you personally saw in a store or on the site."
        ),
    ),
    RetailerSpec(
        id="walmart_ca",
        name="Walmart Canada",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "Walmart's public affiliate API covers Walmart.com, not Walmart.ca, and its "
            "terms limit that API to advertising Walmart.com products. They forbid using "
            "it to analyze Walmart pricing or availability. Canada marketplace APIs are "
            "for a seller's own listings. This project does not call those APIs and does "
            "not scrape walmart.ca. Record a price you observed, or import a feed you "
            "are licensed to use."
        ),
    ),
    RetailerSpec(
        id="canadiantire",
        name="Canadian Tire",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "Canadian Tire does not publish a public product, price, or inventory API. "
            "The JSON endpoints used by canadiantire.ca are private site services. "
            "This project does not call them. Record a price you observed, or import a "
            "feed you are licensed to use."
        ),
    ),
    RetailerSpec(
        id="rona",
        name="RONA",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "RONA does not publish a public catalog, price, or store-stock API. "
            "Supplier portals are for vendors and are not a shopper price feed. "
            "This project does not scrape rona.ca. Record a price you observed, or "
            "import a feed you are licensed to use."
        ),
    ),
    RetailerSpec(
        id="bestbuy_ca",
        name="Best Buy Canada",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "developer.bestbuy.com covers bestbuy.com in the United States and Puerto "
            "Rico. Best Buy Canada does not offer that API for bestbuy.ca. This project "
            "does not call bestbuy.ca's private storefront services. Record a price you "
            "observed. The separate Best Buy US connector is labeled United States and "
            "is off until you add your own API key."
        ),
    ),
    RetailerSpec(
        id="costco_ca",
        name="Costco Canada",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "Costco Canada does not publish a public price API. Member pricing sits "
            "behind a login. This project does not bypass that login and does not scrape "
            "costco.ca. Record a price you observed while signed in, for your own notes."
        ),
    ),
    RetailerSpec(
        id="amazon_ca",
        name="Amazon Canada",
        country="CA",
        role="purchase",
        collection="unavailable",
        limitation=(
            "Amazon replaced Product Advertising API 5 with the Creators API. The "
            "Associates license allows that content to send shoppers to Amazon, and it "
            "forbids using the content to send them anywhere else. This arbitrage view "
            "compares retailers and links to the cheaper store, so Creators API data is "
            "not used here. Record an Amazon price you observed yourself if you want it "
            "in the history."
        ),
    ),
    RetailerSpec(
        id="ebay_ca",
        name="eBay Canada",
        country="CA",
        role="resale",
        collection="resale_api",
        limitation=(
            "With your own eBay developer keys, the Browse API can return active "
            "Buy It Now asking prices on eBay.ca. Those are asking prices, not completed "
            "sales. eBay's sold-item data (Marketplace Insights) needs a separate "
            "approval this project does not request. Comps are labeled estimates."
        ),
    ),
    RetailerSpec(
        id="bestbuy_us",
        name="Best Buy US",
        country="US",
        role="purchase",
        collection="official_api",
        limitation=(
            "Optional. Uses the official Best Buy developer API for bestbuy.com only, "
            "and only for SKUs you put on the watchlist. Prices are USD. The API does "
            "not confirm checkout, so those rows stay purchase-not-confirmed. It is not "
            "a Canadian source. Review Best Buy's current API terms before you store data."
        ),
    ),
    RetailerSpec(
        id="lowes_us",
        name="Lowe's US",
        country="US",
        role="purchase",
        collection="unavailable",
        limitation="No permitted data source is connected. The adapter slot is reserved.",
    ),
    RetailerSpec(
        id="homedepot_us",
        name="Home Depot US",
        country="US",
        role="purchase",
        collection="unavailable",
        limitation="No permitted data source is connected. The adapter slot is reserved.",
    ),
    RetailerSpec(
        id="walmart_us",
        name="Walmart US",
        country="US",
        role="purchase",
        collection="unavailable",
        limitation=(
            "Walmart's affiliate API is for advertising Walmart.com products. Its terms "
            "forbid using the API to analyze pricing or availability, so it is not "
            "connected here."
        ),
    ),
    RetailerSpec(
        id="target_us",
        name="Target",
        country="US",
        role="purchase",
        collection="unavailable",
        limitation="No permitted data source is connected. The adapter slot is reserved.",
    ),
    RetailerSpec(
        id="harbor_freight",
        name="Harbor Freight",
        country="US",
        role="purchase",
        collection="unavailable",
        limitation="No permitted data source is connected. The adapter slot is reserved.",
    ),
)

BY_ID = {item.id: item for item in RETAILERS}

CLASS_LABELS = {
    "none": "No anomaly",
    "ordinary_promotion": "Ordinary promotion",
    "significant_clearance": "Significant clearance",
    "exceptional_clearance": "Exceptional clearance",
    "potential_pricing_error": "Potential pricing error",
    "unverified_anomaly": "Unverified anomaly",
}

PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "none": 9}
