export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, cache: "no-store" });
  const text = await response.text();
  let data: { detail?: unknown } | null = null;
  if (text) {
    try {
      data = JSON.parse(text) as { detail?: unknown };
    } catch {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => (typeof item === "object" && item && "msg" in item ? String(item.msg) : String(item))).join(" ")
      : typeof detail === "string"
        ? detail
        : response.statusText;
    throw new Error(message || "Request failed");
  }
  return data as T;
}

export function money(cents: number | null | undefined, currency = "CAD") {
  if (cents == null) return "Unknown";
  const sign = cents < 0 ? "-" : "";
  const absolute = Math.abs(cents);
  const dollars = Math.floor(absolute / 100).toLocaleString("en-CA");
  const remainder = String(absolute % 100).padStart(2, "0");
  return `${sign}$${dollars}.${remainder} ${currency}`;
}

export function percent(value: number | null | undefined) {
  if (value == null) return "Unknown";
  return `${value.toFixed(1)}%`;
}
