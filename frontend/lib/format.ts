/** Format an exact decimal string with thousands separators, without converting through float. */
export function money(raw: string | number | null | undefined, currency?: string | null): string {
  if (raw === null || raw === undefined || raw === "") return "—";
  const value = String(raw).trim();
  // Never reformat something that isn't a plain decimal (e.g. a model returned "N/A"): show it verbatim.
  if (!/^-?\d+(\.\d+)?$/.test(value)) return value;
  const neg = value.startsWith("-");
  const [int, frac = ""] = value.replace("-", "").split(".");
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const decimals = frac.length >= 2 ? frac : frac.padEnd(2, "0");
  const out = `${neg ? "-" : ""}${grouped}.${decimals}`;
  return currency ? `${currency} ${out}` : out;
}

export function usd(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === "") return "$0.00";
  const value = String(raw);
  const neg = value.startsWith("-");
  return `${neg ? "-" : ""}$${money(value.replace("-", ""))}`;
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
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function cls(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export function downloadJson(filename: string, data: unknown): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
