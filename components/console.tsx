"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { DealList } from "@/components/deal-list";
import { api, money } from "@/lib/api";
import type { Deal, HistorySeries, InventoryRow, Retailer, Settings } from "@/lib/types";

const NAV = [
  ["deals", "Live deals"],
  ["errors", "Pricing errors"],
  ["clearance", "Exceptional clearance"],
  ["penny", "Penny items"],
  ["history", "Price history"],
  ["resale", "Resale"],
  ["retailers", "Retailers"],
  ["inventory", "Inventory"],
  ["watchlist", "Watchlist"],
  ["alerts", "Alerts"],
  ["record", "Record a price"],
  ["settings", "Settings"],
] as const;

const TITLES: Record<string, string> = {
  deals: "Live deals",
  errors: "Potential pricing errors",
  clearance: "Exceptional clearance",
  penny: "Penny items",
  history: "Historical price movements",
  resale: "Best resale opportunities",
  retailers: "Retailer overview",
  inventory: "Store inventory",
  watchlist: "Watchlist",
  alerts: "Alert history",
  record: "Record a price you observed",
  settings: "Thresholds and alerts",
};

const VIEWS = new Set(["deals", "errors", "clearance", "penny", "resale"]);

export function Console({ section }: { section: string }) {
  const current = TITLES[section] ? section : "missing";
  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-panel">
        <div className="mx-auto flex max-w-6xl flex-wrap items-end justify-between gap-3 px-4 py-4">
          <div>
            <p className="font-mono text-xs uppercase tracking-[0.18em] text-muted">Retail Signal</p>
            <p className="text-sm text-muted">Greater Montreal by default. Prices stay unlabeled until a real source records them.</p>
          </div>
          <Status />
        </div>
        <nav className="mx-auto flex max-w-6xl flex-wrap gap-1 px-4 pb-3" aria-label="Sections">
          {NAV.map(([id, label]) => (
            <Link
              key={id}
              href={id === "deals" ? "/" : `/${id}`}
              className={`rounded-full px-3 py-1.5 text-sm ${current === id ? "bg-ink text-panel" : "bg-bg text-ink"}`}
              aria-current={current === id ? "page" : undefined}
            >
              {label}
            </Link>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-5">
        <h1 className="mb-4 text-2xl font-semibold tracking-tight">{TITLES[current] || "Unknown section"}</h1>
        {current === "missing" ? <p>That section is not part of this monitor.</p> : null}
        {VIEWS.has(current) ? <DealView view={current} /> : null}
        {current === "history" ? <HistoryView /> : null}
        {current === "retailers" ? <RetailersView /> : null}
        {current === "inventory" ? <InventoryView /> : null}
        {current === "watchlist" ? <WatchView /> : null}
        {current === "alerts" ? <AlertsView /> : null}
        {current === "record" ? <RecordView /> : null}
        {current === "settings" ? <SettingsView /> : null}
      </main>
      <footer className="mx-auto max-w-6xl px-4 py-8 text-sm text-muted">© 2025 Retail Signal</footer>
    </div>
  );
}

function Status() {
  const [text, setText] = useState("Checking the engine…");
  useEffect(() => {
    let stop = false;
    async function tick() {
      try {
        const overview = await api<{ deals: number; unseen_alerts: number }>("/api/engine/overview");
        if (!stop) setText(`${overview.deals} open deals · ${overview.unseen_alerts} unread alerts`);
      } catch (err) {
        if (!stop) setText(err instanceof Error ? err.message : "Engine unavailable");
      }
    }
    void tick();
    const timer = setInterval(() => void tick(), 30000);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, []);
  return <p className="text-sm text-muted">{text}</p>;
}

function DealView({ view }: { view: string }) {
  const [items, setItems] = useState<Deal[]>([]);
  const [retailers, setRetailers] = useState<Retailer[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [filters, setFilters] = useState({
    retailer: "",
    category: "",
    q: "",
    geo: "local",
    min_discount: "",
    min_profit: "",
    min_confidence: "",
    inventory: "any",
  });

  useEffect(() => {
    void api<{ items: Retailer[] }>("/api/engine/retailers")
      .then((payload) => setRetailers(payload.items))
      .catch(() => setRetailers([]));
  }, []);

  useEffect(() => {
    const params = new URLSearchParams({ view, geo: filters.geo, inventory: filters.inventory });
    if (filters.retailer) params.set("retailer", filters.retailer);
    if (filters.category) params.set("category", filters.category);
    if (filters.q) params.set("q", filters.q);
    if (filters.min_discount) params.set("min_discount", filters.min_discount);
    if (filters.min_profit) params.set("min_profit", filters.min_profit);
    if (filters.min_confidence) params.set("min_confidence", filters.min_confidence);
    void api<{ items: Deal[]; categories: string[] }>(`/api/engine/opportunities?${params.toString()}`)
      .then((payload) => {
        setItems(payload.items);
        setCategories(payload.categories);
        setError("");
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load deals."));
  }, [view, filters]);

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm leading-6 text-muted">
        A row is a stored price, not a promise you can buy it. Live verified means someone confirmed checkout.
        Estimated resale is separate from completed sales. Potential pricing errors stay potential.
      </p>
      {view === "resale" ? <ResaleForm /> : null}
      <form className="grid gap-2 rounded-lg border border-line bg-panel p-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(event) => event.preventDefault()}>
        <label className="text-sm">
          Retailer
          <select className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" value={filters.retailer} onChange={(event) => setFilters({ ...filters, retailer: event.target.value })}>
            <option value="">All</option>
            {retailers.filter((item) => item.role === "purchase").map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Category
          <select className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" value={filters.category} onChange={(event) => setFilters({ ...filters, category: event.target.value })}>
            <option value="">All</option>
            {categories.map((category) => (
              <option key={category} value={category}>{category}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Area
          <select className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" value={filters.geo} onChange={(event) => setFilters({ ...filters, geo: event.target.value })}>
            <option value="local">Greater Montreal</option>
            <option value="all">All stored locations</option>
          </select>
        </label>
        <label className="text-sm">
          Inventory
          <select className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" value={filters.inventory} onChange={(event) => setFilters({ ...filters, inventory: event.target.value })}>
            <option value="any">Any</option>
            <option value="verified_units">Verified unit count</option>
            <option value="in_stock">Reported in stock</option>
            <option value="unverified">Unverified</option>
            <option value="out_of_stock">Out of stock</option>
          </select>
        </label>
        <label className="text-sm">
          Min discount vs history %
          <input className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" inputMode="decimal" value={filters.min_discount} onChange={(event) => setFilters({ ...filters, min_discount: event.target.value })} />
        </label>
        <label className="text-sm">
          Min profit after fees $
          <input className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" inputMode="decimal" value={filters.min_profit} onChange={(event) => setFilters({ ...filters, min_profit: event.target.value })} />
        </label>
        <label className="text-sm">
          Min confidence
          <input className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" inputMode="numeric" value={filters.min_confidence} onChange={(event) => setFilters({ ...filters, min_confidence: event.target.value })} />
        </label>
        <label className="text-sm">
          Search
          <input className="mt-1 w-full rounded border border-line bg-panel px-2 py-1.5" value={filters.q} onChange={(event) => setFilters({ ...filters, q: event.target.value })} />
        </label>
      </form>
      {error ? <p className="text-sm text-critical">{error}</p> : null}
      <DealList items={items} />
    </div>
  );
}

function ResaleForm() {
  const [form, setForm] = useState({ upc: "", price: "", currency: "CAD", source: "user_estimate", note: "" });
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/engine/resale-comps", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(form),
      });
      setMessage(
        form.source === "imported_sale"
          ? "Stored as an imported completed sale. Profit uses it only for a product with this UPC."
          : "Stored as your estimate. It is not a completed sale.",
      );
      setForm({ ...form, upc: "", price: "", note: "" });
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not save the comp.");
    }
  }

  return (
    <form className="grid gap-2 rounded-lg border border-line bg-panel p-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(event) => void submit(event)}>
      <label className="text-sm">UPC
        <input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.upc} onChange={(event) => setForm({ ...form, upc: event.target.value })} />
      </label>
      <label className="text-sm">Price
        <input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.price} onChange={(event) => setForm({ ...form, price: event.target.value })} />
      </label>
      <label className="text-sm">Kind
        <select className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.source} onChange={(event) => setForm({ ...form, source: event.target.value })}>
          <option value="user_estimate">My estimate, not a sale</option>
          <option value="imported_sale">Imported completed sale</option>
        </select>
      </label>
      <label className="text-sm">Note
        <input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.note} onChange={(event) => setForm({ ...form, note: event.target.value })} />
      </label>
      <button className="rounded-md bg-ink px-3 py-1.5 text-sm text-panel sm:col-span-2 lg:col-span-4 lg:w-fit" type="submit">Save resale figure</button>
      {message ? <p className="text-sm sm:col-span-2 lg:col-span-4">{message}</p> : null}
    </form>
  );
}

function HistoryView() {
  const [items, setItems] = useState<HistorySeries[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    void api<{ items: HistorySeries[] }>("/api/engine/history")
      .then((payload) => setItems(payload.items))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load history."));
  }, []);
  if (error) return <p className="text-sm text-critical">{error}</p>;
  if (items.length === 0) return <p className="text-sm text-muted">History appears after the same SKU is recorded on at least two different days.</p>;
  return (
    <div className="space-y-2">
      {items.map((item) => (
        <article key={item.offer_id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-panel p-3">
          <div>
            <h2 className="font-medium">{item.name}</h2>
            <p className="text-sm text-muted">{item.retailer_name} · {item.sku || item.upc || "No identifier"}</p>
          </div>
          <Spark points={item.points} />
          <p className="font-mono text-sm">{money(item.points[item.points.length - 1]?.price_cents, item.currency)}</p>
        </article>
      ))}
    </div>
  );
}

function Spark({ points }: { points: { price_cents: number }[] }) {
  const values = points.map((point) => point.price_cents);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const width = 160;
  const height = 36;
  const path = values
    .map((value, index) => {
      const x = values.length === 1 ? 0 : (index / (values.length - 1)) * width;
      const y = max === min ? height / 2 : height - ((value - min) / (max - min)) * (height - 2) - 1;
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-9 w-40" role="img" aria-label="Price over time">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

function RetailersView() {
  const [items, setItems] = useState<Retailer[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  function load() {
    void api<{ items: Retailer[] }>("/api/engine/retailers")
      .then((payload) => setItems(payload.items))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load retailers."));
  }
  useEffect(load, []);

  async function upload(file: File) {
    setMessage("Reading the feed…");
    const text = await file.text();
    try {
      await api("/api/engine/feeds/homedepot-ca", {
        method: "POST",
        headers: { "content-type": "text/csv" },
        body: text,
      });
      setMessage("Feed stored and scored. New rows use the licensed-feed label. Checkout is not confirmed.");
      load();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "The feed was rejected.");
    }
  }

  async function run() {
    setMessage("Running one collection pass…");
    try {
      await api("/api/engine/worker/run", { method: "POST" });
      setMessage("Collection pass finished.");
      load();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "The run failed.");
    }
  }

  if (error) return <p className="text-sm text-critical">{error}</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <button type="button" className="rounded-md bg-ink px-3 py-1.5 text-sm text-panel" onClick={() => void run()}>
          Run collection now
        </button>
        <label className="rounded-md border border-ink px-3 py-1.5 text-sm">
          Upload Home Depot Canada feed
          <input
            className="sr-only"
            type="file"
            accept=".csv,text/csv"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void upload(file);
            }}
          />
        </label>
      </div>
      {message ? <p className="text-sm">{message}</p> : null}
      {items.map((item) => (
        <article key={item.id} className="rounded-lg border border-line bg-panel p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold">{item.name}</h2>
            <p className="font-mono text-xs uppercase text-muted">{item.country} · {item.state.replaceAll("_", " ")}</p>
          </div>
          <p className="mt-2 text-sm leading-6">{item.limitation}</p>
          <p className="mt-2 text-sm text-muted">{item.detail}</p>
        </article>
      ))}
    </div>
  );
}

function InventoryView() {
  const [geo, setGeo] = useState("local");
  const [items, setItems] = useState<InventoryRow[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    void api<{ items: InventoryRow[] }>(`/api/engine/inventory?geo=${geo}`)
      .then((payload) => setItems(payload.items))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load inventory."));
  }, [geo]);
  return (
    <div className="space-y-3">
      <label className="text-sm">
        Area
        <select className="ml-2 rounded border border-line bg-panel px-2 py-1" value={geo} onChange={(event) => setGeo(event.target.value)}>
          <option value="local">Greater Montreal</option>
          <option value="all">All stored locations</option>
        </select>
      </label>
      {error ? <p className="text-sm text-critical">{error}</p> : null}
      {items.length === 0 ? <p className="text-sm text-muted">No store-level rows are stored. A city or store has to come from a feed or from a price you record. Inventory is not guessed.</p> : null}
      {items.map((item) => (
        <article key={item.id} className="rounded-lg border border-line bg-panel p-3 text-sm">
          <h2 className="font-medium">{item.name}</h2>
          <p className="text-muted">{item.retailer_name} · {item.store_name}{item.city ? `, ${item.city}` : ""}{item.in_area == null ? " · location unverified" : ""}</p>
          <p className="mt-1">{money(item.price_cents, item.currency)} · {item.inventory_label}</p>
          <p>Online only: {flag(item.online_only)} · Pickup: {flag(item.pickup_available)} · Delivery: {flag(item.delivery_available)}</p>
          <p>{item.purchasable ? "Purchase confirmed." : "Purchase not confirmed."} {item.purchasable_basis}</p>
        </article>
      ))}
    </div>
  );
}

function flag(value: number | null) {
  if (value == null) return "Unknown";
  return value ? "Yes" : "No";
}

function WatchView() {
  const [items, setItems] = useState<{ id: number; retailer_id: string; sku: string | null; upc: string | null; name: string | null; note: string | null }[]>([]);
  const [retailers, setRetailers] = useState<Retailer[]>([]);
  const [form, setForm] = useState({ retailer_id: "bestbuy_us", sku: "", upc: "", name: "", note: "" });
  const [message, setMessage] = useState("");

  function load() {
    void api<{ items: typeof items }>("/api/engine/watchlist").then((payload) => setItems(payload.items)).catch((err: unknown) => setMessage(err instanceof Error ? err.message : "Could not load the watchlist."));
  }
  useEffect(() => {
    load();
    void api<{ items: Retailer[] }>("/api/engine/retailers").then((payload) => setRetailers(payload.items));
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/engine/watchlist", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(form),
      });
      setMessage("Saved. Best Buy US checks numeric SKUs on this list when an API key is set. Canadian stores are not polled from this list.");
      setForm({ ...form, sku: "", upc: "", name: "", note: "" });
      load();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not save.");
    }
  }

  return (
    <div className="space-y-4">
      <form className="grid gap-2 rounded-lg border border-line bg-panel p-3 sm:grid-cols-2" onSubmit={(event) => void submit(event)}>
        <label className="text-sm">Retailer
          <select className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.retailer_id} onChange={(event) => setForm({ ...form, retailer_id: event.target.value })}>
            {retailers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <label className="text-sm">SKU<input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.sku} onChange={(event) => setForm({ ...form, sku: event.target.value })} /></label>
        <label className="text-sm">UPC<input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.upc} onChange={(event) => setForm({ ...form, upc: event.target.value })} /></label>
        <label className="text-sm">Name<input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
        <label className="text-sm sm:col-span-2">Note<input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.note} onChange={(event) => setForm({ ...form, note: event.target.value })} /></label>
        <button className="rounded-md bg-ink px-3 py-1.5 text-sm text-panel sm:col-span-2 sm:w-fit" type="submit">Add to watchlist</button>
      </form>
      {message ? <p className="text-sm">{message}</p> : null}
      {items.map((item) => (
        <div key={item.id} className="flex items-center justify-between gap-3 rounded-lg border border-line bg-panel p-3 text-sm">
          <p>{item.name || "Unnamed"} · {item.retailer_id} · {item.sku || item.upc || "no id"}</p>
          <button
            type="button"
            className="text-sm underline"
            onClick={() => void api(`/api/engine/watchlist/${item.id}`, { method: "DELETE" }).then(load)}
          >
            Remove
          </button>
        </div>
      ))}
    </div>
  );
}

function AlertsView() {
  const [items, setItems] = useState<{ id: number; channel: string; priority: string; status: string; created_at: string; seen: number; payload: string }[]>([]);
  const [error, setError] = useState("");
  function load() {
    void api<{ items: typeof items }>("/api/engine/alerts")
      .then((payload) => setItems(payload.items))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load alerts."));
  }
  useEffect(load, []);
  if (error) return <p className="text-sm text-critical">{error}</p>;
  if (items.length === 0) return <p className="text-sm text-muted">No alerts yet. An unchanged price does not send another one.</p>;
  return (
    <div className="space-y-2">
      {items.map((item) => {
        let text = "";
        try {
          text = String((JSON.parse(item.payload) as { text?: string }).text || "");
        } catch {
          text = item.payload;
        }
        return (
          <article key={item.id} className="rounded-lg border border-line bg-panel p-3">
            <p className="text-xs uppercase text-muted">{item.priority} · {item.channel} · {item.status} · {new Date(item.created_at).toLocaleString("en-CA", { timeZone: "America/Toronto" })}</p>
            <pre className="mt-2 whitespace-pre-wrap font-sans text-sm leading-6">{text}</pre>
            {item.seen ? null : (
              <button type="button" className="mt-2 text-sm underline" onClick={() => void api(`/api/engine/alerts/${item.id}/seen`, { method: "POST" }).then(load)}>
                Mark read
              </button>
            )}
          </article>
        );
      })}
    </div>
  );
}

function RecordView() {
  const [retailers, setRetailers] = useState<Retailer[]>([]);
  const [message, setMessage] = useState("");
  const [form, setForm] = useState({
    retailer_id: "homedepot_ca",
    name: "",
    price: "",
    list_price: "",
    sku: "",
    upc: "",
    manufacturer: "",
    model_number: "",
    category: "",
    currency: "CAD",
    url: "",
    image_url: "",
    store_name: "",
    city: "",
    region: "QC",
    quantity: "",
    saw_it_myself: false,
    checkout_confirmed: false,
  });
  useEffect(() => {
    void api<{ items: Retailer[] }>("/api/engine/retailers").then((payload) => setRetailers(payload.items.filter((item) => item.role === "purchase")));
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/engine/observations", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          ...form,
          quantity: form.quantity === "" ? null : Number(form.quantity),
        }),
      });
      setMessage("Recorded. It is labeled as a price you observed. It is purchasable only if you checked checkout.");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not record the price.");
    }
  }

  const field = (key: keyof typeof form, label: string, type = "text") => (
    <label className="text-sm">
      {label}
      <input
        className="mt-1 w-full rounded border border-line px-2 py-1.5"
        type={type}
        value={String(form[key])}
        onChange={(event) => setForm({ ...form, [key]: type === "checkbox" ? event.target.checked : event.target.value })}
        checked={type === "checkbox" ? Boolean(form[key]) : undefined}
      />
    </label>
  );

  return (
    <form className="grid max-w-3xl gap-3 rounded-lg border border-line bg-panel p-4 sm:grid-cols-2" onSubmit={(event) => void submit(event)}>
      <label className="text-sm sm:col-span-2">Retailer
        <select className="mt-1 w-full rounded border border-line px-2 py-1.5" value={form.retailer_id} onChange={(event) => setForm({ ...form, retailer_id: event.target.value })}>
          {retailers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      {field("name", "Product name")}
      {field("price", "Price you saw")}
      {field("list_price", "Struck-through price, if shown")}
      {field("sku", "SKU")}
      {field("upc", "UPC")}
      {field("manufacturer", "Manufacturer")}
      {field("model_number", "Model")}
      {field("category", "Category")}
      {field("url", "Product URL")}
      {field("store_name", "Store")}
      {field("city", "City")}
      {field("quantity", "Units you counted, if you counted")}
      <label className="flex items-start gap-2 text-sm sm:col-span-2">
        <input type="checkbox" checked={form.saw_it_myself} onChange={(event) => setForm({ ...form, saw_it_myself: event.target.checked })} />
        I personally saw this price on the retailer site or in the store.
      </label>
      <label className="flex items-start gap-2 text-sm sm:col-span-2">
        <input type="checkbox" checked={form.checkout_confirmed} onChange={(event) => setForm({ ...form, checkout_confirmed: event.target.checked })} />
        I reached checkout and the price was still available to buy.
      </label>
      <button className="rounded-md bg-ink px-3 py-2 text-sm text-panel sm:col-span-2 sm:w-fit" type="submit">Save observation</button>
      {message ? <p className="text-sm sm:col-span-2">{message}</p> : null}
    </form>
  );
}

function SettingsView() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => {
    void api<Settings>("/api/engine/settings").then(setSettings).catch((err: unknown) => setMessage(err instanceof Error ? err.message : "Could not load settings."));
  }, []);
  if (!settings) return <p className="text-sm">{message || "Loading settings…"}</p>;
  const values = settings.values;

  function update(key: string, value: string) {
    setSettings({ ...settings!, values: { ...settings!.values, [key]: value } });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const numeric = [
      "min_discount_pct",
      "min_return_pct",
      "fee_percent",
      "geo_radius_km",
      "poll_interval_seconds",
      "critical_confidence",
      "min_history",
      "min_span_days",
      "sudden_hours",
      "stale_hours",
    ];
    const payload: Record<string, string | number> = {};
    for (const key of numeric) payload[key] = values[key];
    payload.min_profit_cents = Math.round(Number(values.min_profit_dollars ?? Number(values.min_profit_cents) / 100) * 100);
    payload.fee_fixed_cents = Math.round(Number(values.fee_fixed_dollars ?? Number(values.fee_fixed_cents) / 100) * 100);
    payload.penny_max_cents = Math.round(Number(values.penny_max_dollars ?? Number(values.penny_max_cents) / 100) * 100);
    payload.dashboard_min_priority = values.dashboard_min_priority;
    payload.external_min_priority = values.external_min_priority;
    payload.geo_label = values.geo_label;
    try {
      const saved = await api<{ values: Settings["values"] }>("/api/engine/settings", {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ values: payload }),
      });
      setSettings({
        channels: settings.channels,
        values: {
          ...saved.values,
          min_profit_dollars: Number(saved.values.min_profit_cents) / 100,
          fee_fixed_dollars: Number(saved.values.fee_fixed_cents) / 100,
          penny_max_dollars: Number(saved.values.penny_max_cents) / 100,
        },
      });
      setMessage("Saved. Existing offers were scored again with these rules.");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not save.");
    }
  }

  const dollars = {
    min_profit_dollars: values.min_profit_dollars ?? Number(values.min_profit_cents) / 100,
    fee_fixed_dollars: values.fee_fixed_dollars ?? Number(values.fee_fixed_cents) / 100,
    penny_max_dollars: values.penny_max_dollars ?? Number(values.penny_max_cents) / 100,
  };

  return (
    <form className="grid max-w-3xl gap-3 rounded-lg border border-line bg-panel p-4 sm:grid-cols-2" onSubmit={(event) => void save(event)}>
      <p className="text-sm leading-6 text-muted sm:col-span-2">
        A deal meets your rules only when the discount versus historical median, the profit after fees, and the return all clear these numbers.
        Fees default to 13.25% plus $0.30, which is an estimate, not a marketplace invoice.
        Telegram: {settings.channels.telegram ? "configured" : "not configured"}. Discord: {settings.channels.discord ? "configured" : "not configured"}. Email: {settings.channels.email ? "configured" : "not configured"}.
        Tokens stay in the environment file, not in this form.
      </p>
      <NumberField label="Minimum discount vs history %" value={values.min_discount_pct} onChange={(value) => update("min_discount_pct", value)} />
      <NumberField label="Minimum profit after fees $" value={dollars.min_profit_dollars} onChange={(value) => update("min_profit_dollars", value)} />
      <NumberField label="Minimum return %" value={values.min_return_pct} onChange={(value) => update("min_return_pct", value)} />
      <NumberField label="Fee percent" value={values.fee_percent} onChange={(value) => update("fee_percent", value)} />
      <NumberField label="Fixed fee $" value={dollars.fee_fixed_dollars} onChange={(value) => update("fee_fixed_dollars", value)} />
      <NumberField label="Penny threshold $" value={dollars.penny_max_dollars} onChange={(value) => update("penny_max_dollars", value)} />
      <NumberField label="History points required" value={values.min_history} onChange={(value) => update("min_history", value)} />
      <NumberField label="History span days" value={values.min_span_days} onChange={(value) => update("min_span_days", value)} />
      <NumberField label="Sudden-drop window hours" value={values.sudden_hours} onChange={(value) => update("sudden_hours", value)} />
      <NumberField label="Critical confidence minimum" value={values.critical_confidence} onChange={(value) => update("critical_confidence", value)} />
      <NumberField label="Greater Montreal radius km" value={values.geo_radius_km} onChange={(value) => update("geo_radius_km", value)} />
      <NumberField label="Poll interval seconds" value={values.poll_interval_seconds} onChange={(value) => update("poll_interval_seconds", value)} />
      <label className="text-sm">Dashboard alerts from
        <select className="mt-1 w-full rounded border border-line px-2 py-1.5" value={String(values.dashboard_min_priority)} onChange={(event) => update("dashboard_min_priority", event.target.value)}>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
          <option value="critical">Critical</option>
        </select>
      </label>
      <label className="text-sm">External alerts from
        <select className="mt-1 w-full rounded border border-line px-2 py-1.5" value={String(values.external_min_priority)} onChange={(event) => update("external_min_priority", event.target.value)}>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
          <option value="critical">Critical</option>
        </select>
      </label>
      <button className="rounded-md bg-ink px-3 py-2 text-sm text-panel sm:col-span-2 sm:w-fit" type="submit">Save and rescore</button>
      {message ? <p className="text-sm sm:col-span-2">{message}</p> : null}
    </form>
  );
}

function NumberField({ label, value, onChange }: { label: string; value: string | number; onChange: (value: string) => void }) {
  return (
    <label className="text-sm">
      {label}
      <input className="mt-1 w-full rounded border border-line px-2 py-1.5" value={String(value)} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}
