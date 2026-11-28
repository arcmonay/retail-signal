# Retail Signal

Retail Signal stores price history, scores unusual discounts, and sends alerts. It does not scrape retailer websites, impersonate a browser, or call a store's private APIs.

A price is marked purchasable only when the person who recorded it confirms they reached checkout. A low price is not labeled a confirmed pricing error.

## Run it

```powershell
py -3 -m pip install -r requirements.txt
py -3 -m uvicorn engine.api:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
npm install
npm run dev
```

Open http://127.0.0.1:3000

The engine listens on your machine only. Copy `.env.example` to `.env` when you have keys. Leave the token blank for local use.

```powershell
py -3 -m pytest -q
py -3 -m engine.worker --once
```

The API process also runs a pass on startup and then on the poll interval (`ENGINE_LOOP=1`). Set `ENGINE_LOOP=0` if a separate `python -m engine.worker --loop` is the only scheduler.

SQLite at `data/retail-signal.db` is the default. For Postgres, start `docker compose up -d` and set:

```text
DATABASE_URL=postgresql+psycopg://retail:retail@localhost:5432/retail_signal
```

## Where prices come from

| Source | What it does |
| --- | --- |
| Home Depot Canada feed | Reads `data/feeds/homedepot-ca.csv`, a file you are licensed to store. Column template: `data/feeds/homedepot-ca.template.csv`. |
| Price you observed | You type a price you saw. Checkout stays unconfirmed unless you say you completed it. |
| Best Buy US API | Optional. Watchlist SKUs only, USD, `bestbuy.com`. Not Best Buy Canada. |
| eBay Browse API | Optional. Active asking prices on the marketplace in `EBAY_MARKETPLACE` (default `EBAY_CA`). Not completed sales. |
| Imported completed sales | A price you supply and mark as a completed sale. |

Walmart Canada, Canadian Tire, RONA, Best Buy Canada, Costco Canada, and Amazon Canada have no connector. The retailer page states why. Amazon's Creators API license does not allow this kind of cross-store comparison, and Walmart's affiliate terms forbid price analysis.

## How a deal is scored

History is the median of earlier observations of the same SKU, not the struck-through price. A potential pricing error requires a one-step collapse, a large gap versus that median, and enough history. Stepped markdowns are clearance. A big compare-at price with no history stays an unverified anomaly. Confidence never reaches 100.

Your default rules, all editable: 70% below the historical median, $50 profit after the configured fee, and 100% return. All three are required. Fees default to 13.25% plus $0.30 and are an estimate.

Alerts are not repeated while the price, class, and priority stay the same.

## Cost

Running it on this PC is free. A small VPS to keep the worker up is about $5–12 a month. Postgres can stay on that machine or on a free managed tier. Telegram, Discord, the Best Buy developer key, and eBay Browse keys are free. Licensed retail feeds, if a merchant approves you, are usually free to affiliates and are a contract, not a scraper bill. This project does not need a GPU.

## Deploy

Import `arcmonay/retail-signal` as a new Vercel project for the dashboard. The worker has to run on a machine that stays on. Do not attach this repo to an old Vercel project.
