"use client";

import { Braces, FileText, Loader2 } from "lucide-react";
import { useState } from "react";
import { api, type ExtractedData } from "@/lib/api";
import { cls, money } from "@/lib/format";
import { Card, ConfidenceBadge, Empty } from "./ui";

const HEADER_FIELDS: [keyof ExtractedData, string][] = [
  ["vendor_name", "Vendor"],
  ["vendor_tax_id", "GSTIN"],
  ["invoice_number", "Invoice #"],
  ["invoice_date", "Invoice date"],
  ["due_date", "Due date"],
  ["po_number", "PO reference"],
  ["currency", "Currency"],
  ["bank_last4", "Remit acct (last 4)"],
];

const TOTAL_FIELDS: [keyof ExtractedData, string][] = [
  ["subtotal", "Subtotal"],
  ["tax_amount", "Tax"],
  ["shipping_freight", "Shipping / freight"],
  ["grand_total", "Grand total"],
];

type PdfState = { state: "loading" } | { state: "ready"; url: string } | { state: "missing"; message: string };

/**
 * Decide what the Source PDF tab shows from the run record, so we never embed a 404 error page
 * (seeded historical runs have no stored PDF). The iframe loads the API URL directly, which every
 * browser's built-in PDF viewer handles.
 */
function pdfState(runId: number, hasPdf: boolean | undefined): PdfState {
  if (hasPdf === undefined) return { state: "loading" };
  if (!hasPdf) return { state: "missing", message: "No PDF on file: this is a historical record imported with the seed data." };
  return { state: "ready", url: api.pdfUrl(runId) };
}

/** Render any extracted value safely: objects never reach JSX as children. */
function show(v: unknown): string | null {
  if (v === null || v === undefined || v === "") return null;
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

export default function DocumentPane({
  runId,
  extracted,
  hasPdf,
}: {
  runId: number;
  extracted: ExtractedData | null;
  /** From the run record; undefined while it loads. */
  hasPdf?: boolean;
}) {
  const [tab, setTab] = useState<"pdf" | "json">("pdf");
  const conf = extracted?.field_confidence ?? {};
  const pdf = pdfState(runId, hasPdf);

  return (
    <Card className="flex h-[760px] flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-slate-100 px-3 py-2">
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-sm">
          {(
            [
              ["pdf", "Source PDF", FileText],
              ["json", "Extracted JSON", Braces],
            ] as const
          ).map(([key, label, Icon]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={cls(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-medium transition",
                tab === key ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800",
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>
        <span className="num text-xs text-slate-400">run #{runId}</span>
      </div>

      {tab === "pdf" ? (
        pdf.state === "ready" ? (
          <iframe key={pdf.url} src={pdf.url} title="Invoice PDF" className="h-full w-full flex-1 bg-slate-100" />
        ) : pdf.state === "loading" ? (
          <div className="flex flex-1 items-center justify-center bg-slate-50 text-sm text-slate-500">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading PDF…
          </div>
        ) : (
          <Empty>{pdf.message}</Empty>
        )
      ) : !extracted ? (
        <Empty>Extraction data appears here once the run finishes extracting.</Empty>
      ) : (
        <div className="flex-1 space-y-5 overflow-auto p-4">
          <section>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Header fields</h3>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {HEADER_FIELDS.map(([k, label]) => (
                  <tr key={k}>
                    <td className="py-1.5 pr-3 text-slate-500">{label}</td>
                    <td className="num py-1.5 text-slate-900">{show(extracted[k]) ?? <span className="text-slate-400">null</span>}</td>
                    <td className="py-1.5 text-right">
                      <ConfidenceBadge value={conf[k as string]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section>
            <h3 className="mb-2 flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500">
              Line items <ConfidenceBadge value={conf.line_items} />
            </h3>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr className="border-b border-slate-200">
                  <th className="py-1.5 font-medium">SKU</th>
                  <th className="py-1.5 font-medium">Description</th>
                  <th className="py-1.5 text-right font-medium">Qty</th>
                  <th className="py-1.5 text-right font-medium">Unit</th>
                  <th className="py-1.5 text-right font-medium">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(Array.isArray(extracted.line_items) ? extracted.line_items : []).map((li, i) => (
                  <tr key={i}>
                    <td className="num py-1.5 pr-2 text-xs text-slate-600">{show(li.sku) ?? "—"}</td>
                    <td className="py-1.5 pr-2 text-slate-800">{show(li.description) ?? "—"}</td>
                    <td className="num py-1.5 text-right">{show(li.qty) ?? "—"}</td>
                    <td className="num py-1.5 text-right">{money(li.unit_price, extracted.currency)}</td>
                    <td className="num py-1.5 text-right">{money(li.total, extracted.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Totals (as printed)</h3>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {TOTAL_FIELDS.map(([k, label]) => (
                  <tr key={k}>
                    <td className="py-1.5 text-slate-500">{label}</td>
                    <td className={cls("num py-1.5 text-right", k === "grand_total" && "font-semibold")}>
                      {money(extracted[k] as string | null, extracted.currency)}
                    </td>
                    <td className="w-16 py-1.5 text-right">
                      <ConfidenceBadge value={conf[k as string]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <details className="rounded-lg border border-slate-200">
            <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-slate-600">Raw JSON</summary>
            <pre className="num max-h-80 overflow-auto bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-100">
              {JSON.stringify(extracted, null, 2)}
            </pre>
          </details>
        </div>
      )}
    </Card>
  );
}
