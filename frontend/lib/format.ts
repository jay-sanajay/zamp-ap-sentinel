/** Format an exact decimal string as rupees with Indian (lakh/crore) grouping, without converting through
 *  float. A foreign-currency invoice keeps its ISO code instead of the rupee sign. */
export function money(raw: string | number | null | undefined, currency?: string | null): string {
  if (raw === null || raw === undefined || raw === "") return "—";
  const value = String(raw).trim();
  // Never reformat something that isn't a plain decimal (e.g. a model returned "N/A"): show it verbatim.
  if (!/^-?\d+(\.\d+)?$/.test(value)) return value;
  const neg = value.startsWith("-");
  const [int, frac = ""] = value.replace("-", "").split(".");
  const grouped = int.replace(/\B(?=(\d{2})*\d{3}$)/g, ",");
  const decimals = frac.length >= 2 ? frac : frac.padEnd(2, "0");
  const code = (currency || "INR").toUpperCase();
  return `${neg ? "-" : ""}${code === "INR" ? "₹" : `${code} `}${grouped}.${decimals}`;
}

/** Rupee amount that shows zero rather than a dash when absent (cost badges and KPIs). */
export function inr(raw: string | number | null | undefined): string {
  return raw === null || raw === undefined || raw === "" ? "₹0.00" : money(raw);
}

/** Display-only ratio for progress bars (precision irrelevant there). */
export function ratio(part: string, whole: string): number {
  const w = parseFloat(whole);
  if (!w) return 0;
  return Math.max(0, Math.min(1, parseFloat(part) / w));
}

export function ms(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${v} ms`;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function cls(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export function downloadJson(filename: string, data: unknown): void {
  downloadBlob(filename, new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
}

export function downloadBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
