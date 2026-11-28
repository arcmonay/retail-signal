"use client";

import { useState } from "react";
import { api, money, percent } from "@/lib/api";
import type { Deal } from "@/lib/types";

const priorityClass: Record<string, string> = {
  critical: "bg-critical text-white",
  high: "bg-high text-white",
  medium: "bg-medium text-white",
  low: "bg-low text-white",
};

export function DealList({ items }: { items: Deal[] }) {
  if (items.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-line bg-panel px-4 py-10 text-center">
        <p className="text-base font-medium">No stored opportunities match these filters.</p>
        <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-muted">
          Nothing here is invented. Home Depot Canada is read from a licensed feed file, not from the website.
          Other Canadian retailers are recorded only when you enter a price you saw yourself.
        </p>
      </div>
    );
  }
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      {items.map((deal) => (
        <DealCard key={deal.id} deal={deal} />
      ))}
    </div>
  );
}

function DealCard({ deal }: { deal: Deal }) {
  const [open, setOpen] = useState(false);
  const [points, setPoints] = useState<{ observed_at: string; price_cents: number; price_label: string }[] | null>(null);
  const [error, setError] = useState("");
  const location = deal.store_name
    ? [deal.store_name, deal.city].filter(Boolean).join(", ")
    : "Location not provided";

  async function loadHistory() {
    setOpen(true);
    if (points) return;
    try {
      const payload = await api<{ points: { observed_at: string; price_cents: number; price_label: string }[] }>(
        `/api/engine/offers/${deal.offer_id}/history`,
      );
      setPoints(payload.points);
    } catch (err) {
      setError(err instanceof Error ? err.message : "History could not be loaded.");
    }
  }

  return (
    <article className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
      <div className="flex gap-3">
        {deal.image_url ? (
          // Retailer image hosts are not known ahead of time, so this stays a plain image.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={deal.image_url} alt="" className="h-20 w-20 shrink-0 rounded-md border border-line object-cover" />
        ) : (
          <div className="flex h-20 w-20 shrink-0 items-center justify-center rounded-md border border-line text-center text-xs text-muted">
            No image
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap gap-1.5">
            <span className={`rounded px-1.5 py-0.5 text-xs font-medium uppercase tracking-wide ${priorityClass[deal.priority] || "bg-ink text-panel"}`}>
              {deal.priority}
            </span>
            <span className="rounded bg-bg px-1.5 py-0.5 text-xs">{deal.classification_label}</span>
            {deal.meets_thresholds ? (
              <span className="rounded bg-bg px-1.5 py-0.5 text-xs">Meets your profit rules</span>
            ) : null}
          </div>
          <h2 className="mt-1 text-base font-semibold leading-snug">{deal.name}</h2>
          <p className="text-sm text-muted">{deal.retailer_name}</p>
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
        <Fact label="Current price" value={money(deal.price_cents, deal.currency)} />
        <Fact label="List price" value={money(deal.list_price_cents, deal.currency)} />
        <Fact label="Vs history" value={percent(deal.discount_vs_history_pct)} />
        <Fact label="Vs list" value={percent(deal.discount_vs_list_pct)} />
        <Fact label="Price status" value={deal.price_label} />
        <Fact label="Confidence" value={`${deal.confidence}/100`} />
        <Fact label="Location" value={deal.in_area == null ? `${location} · location unverified` : location} />
        <Fact label="Inventory" value={deal.inventory_label} />
        <Fact label="SKU" value={deal.sku || "Unknown"} />
        <Fact label="UPC" value={deal.upc || "Unknown"} />
        <Fact label="Estimated resale" value={money(deal.estimated_resale_cents, deal.currency)} />
        <Fact label="Profit after fees" value={money(deal.profit_after_fees_cents, deal.currency)} />
        <Fact label="Gross profit" value={money(deal.gross_profit_cents, deal.currency)} />
        <Fact label="Return" value={percent(deal.return_pct)} />
      </dl>

      <p className="text-sm leading-5 text-muted">{deal.resale_note}</p>
      <p className="text-sm leading-5 text-muted">{deal.market_note}</p>
      <p className="text-sm leading-5">
        {deal.purchasable ? "Purchase confirmed by the person who recorded it." : "Purchase not confirmed."}{" "}
        {deal.purchasable_basis}
      </p>
      {deal.classification === "potential_pricing_error" || deal.classification === "unverified_anomaly" ? (
        <p className="text-sm font-medium">This is not a confirmed pricing error.</p>
      ) : null}
      {deal.reasons.length > 0 ? (
        <ul className="list-disc space-y-1 pl-4 text-sm leading-5 text-muted">
          {deal.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      ) : null}
      <div className="mt-auto flex flex-wrap gap-2">
        {deal.url ? (
          <a className="rounded-md border border-ink px-3 py-1.5 text-sm" href={deal.url} target="_blank" rel="noreferrer">
            Open product
          </a>
        ) : null}
        <button type="button" className="rounded-md border border-line px-3 py-1.5 text-sm" onClick={loadHistory}>
          Price history
        </button>
      </div>
      {open ? (
        <div className="border-t border-line pt-2 text-sm">
          {error ? <p>{error}</p> : null}
          {points ? (
            <ol className="space-y-1">
              {points.map((point) => (
                <li key={point.observed_at} className="flex justify-between gap-3 font-mono text-xs">
                  <span>{new Date(point.observed_at).toLocaleString("en-CA", { timeZone: "America/Toronto" })}</span>
                  <span>{money(point.price_cents, deal.currency)}</span>
                  <span className="text-muted">{point.price_label}</span>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-muted">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}
