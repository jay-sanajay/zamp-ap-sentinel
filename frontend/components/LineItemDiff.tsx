"use client";

import { AlertTriangle, CheckCircle2, GitCompareArrows, Info, XCircle } from "lucide-react";
import type { ReconLine, Reconciliation } from "@/lib/api";
import { cls, money } from "@/lib/format";
import { Card, CardHeader } from "./ui";

type Tone = "ok" | "review" | "block" | "info";

const ROW_TONE: Record<ReconLine["status"], Tone> = {
  MATCH: "ok", BUNDLED: "info", TAX_INCLUDED: "info", PRICE_UNDER: "info",
  PRICE_OVER: "review", NOT_ON_PO: "review", QTY_OVER: "block",
};
const ROW_LABEL: Record<ReconLine["status"], string> = {
  MATCH: "Match", BUNDLED: "Bundled", TAX_INCLUDED: "GST incl.", PRICE_UNDER: "Under PO price",
  PRICE_OVER: "Price over", NOT_ON_PO: "Not on PO", QTY_OVER: "Qty overbilled",
};
const CHIP: Record<Tone, string> = {
  ok: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  review: "bg-amber-50 text-amber-900 ring-amber-200",
  block: "bg-rose-50 text-rose-800 ring-rose-200",
  info: "bg-slate-100 text-slate-700 ring-slate-200",
};
const ROW_BG: Record<Tone, string> = { ok: "bg-emerald-50/40", review: "bg-amber-50/60", block: "bg-rose-50/60", info: "" };

function ToneIcon({ tone }: { tone: Tone }) {
  const cn = "h-3.5 w-3.5 shrink-0";
  if (tone === "ok") return <CheckCircle2 className={cn} />;
  if (tone === "block") return <XCircle className={cn} />;
  if (tone === "review") return <AlertTriangle className={cn} />;
  return <Info className={cn} />;
}

export default function LineItemDiff({ rec }: { rec: Reconciliation }) {
  const rs = (v: string | null) => (v === null ? "—" : money(v, rec.currency));
  const signed = (v: string) => (v.startsWith("-") || /^0(\.0+)?$/.test(v) ? rs(v) : `+${rs(v)}`);
  const problems = rec.flags.filter((f) => f.severity === "REVIEW" || f.severity === "BLOCK");
  const flagTone = (s: string): Tone => (s === "BLOCK" ? "block" : s === "REVIEW" ? "review" : s === "OK" ? "ok" : "info");

  return (
    <Card>
      <CardHeader
        title={`Line-item reconciliation · ${rec.po_number}`}
        icon={<GitCompareArrows className="h-4 w-4 text-slate-500" />}
        right={
          <span className="text-xs text-slate-500">
            {rec.match_method === "IMPLICIT_LLM" ? "PO inferred by AI, verified in code" : "PO quoted on the invoice"}
          </span>
        }
      />
      <div className="flex flex-wrap gap-2 px-4 pt-3">
        {problems.length === 0 && (
          <span className={cls("inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium ring-1 ring-inset", CHIP.ok)}>
            <ToneIcon tone="ok" /> No line-level discrepancy
          </span>
        )}
        {rec.flags.map((f, i) => (
          <span
            key={i}
            className={cls("inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium ring-1 ring-inset", CHIP[flagTone(f.severity)])}
          >
            <ToneIcon tone={flagTone(f.severity)} /> {f.label}
          </span>
        ))}
      </div>

      <div className="overflow-x-auto px-4 py-3">
        <table className="w-full text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th rowSpan={2} className="py-1 pr-3 text-left align-bottom font-medium">Item</th>
              <th colSpan={3} className="border-b border-slate-200 px-2 py-1 text-center font-semibold text-slate-700">Invoice</th>
              <th colSpan={3} className="border-b border-slate-200 px-2 py-1 text-center font-semibold text-slate-700">Purchase order</th>
              <th rowSpan={2} className="px-2 py-1 text-right align-bottom font-medium">Variance</th>
              <th rowSpan={2} className="py-1 pl-2 text-left align-bottom font-medium">Result</th>
            </tr>
            <tr>
              {["Qty", "Unit price", "Total", "Qty", "Unit price", "Line total"].map((h, i) => (
                <th key={i} className="px-2 py-1 text-right font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 border-t border-slate-200">
            {rec.lines.map((li) => {
              const tone = ROW_TONE[li.status];
              return (
                <tr key={li.line} className={ROW_BG[tone]}>
                  <td className="min-w-[180px] py-2 pr-3">
                    <div className="text-slate-800">{li.description ?? "—"}</div>
                    <div className="num text-[11px] text-slate-400">{li.sku ?? li.po_sku ?? "no SKU"}</div>
                  </td>
                  <td className="num px-2 py-2 text-right">{li.invoice_qty ?? "—"}</td>
                  <td className="num px-2 py-2 text-right">{rs(li.invoice_unit_price)}</td>
                  <td className="num px-2 py-2 text-right font-medium">{rs(li.invoice_total)}</td>
                  <td className="num px-2 py-2 text-right text-slate-600">{li.po_qty ?? "—"}</td>
                  <td className="num px-2 py-2 text-right text-slate-600">{rs(li.po_unit_price)}</td>
                  <td className="num px-2 py-2 text-right text-slate-600">{rs(li.po_line_total)}</td>
                  <td
                    className={cls("num px-2 py-2 text-right font-medium",
                      tone === "block" ? "text-rose-700" : tone === "review" ? "text-amber-700" : tone === "ok" ? "text-emerald-700" : "text-slate-500")}
                  >
                    {li.variance === null ? "—" : signed(li.variance)}
                  </td>
                  <td className="py-2 pl-2">
                    <span title={li.note} className={cls("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", CHIP[tone])}>
                      <ToneIcon tone={tone} /> {ROW_LABEL[li.status]}
                    </span>
                  </td>
                </tr>
              );
            })}
            {rec.freight !== "0.00" && (
              <tr className={rec.freight_excess === "0.00" ? ROW_BG.ok : ROW_BG.review}>
                <td className="py-2 pr-3">
                  <div className="text-slate-800">Freight</div>
                  <div className="text-[11px] text-slate-400">Not priced on the PO; PO side shows the learned allowance</div>
                </td>
                <td colSpan={2} />
                <td className="num px-2 py-2 text-right font-medium">{rs(rec.freight)}</td>
                <td colSpan={2} />
                <td className="num px-2 py-2 text-right text-slate-600">{rs(rec.freight_allowance)}</td>
                <td className={cls("num px-2 py-2 text-right font-medium", rec.freight_excess === "0.00" ? "text-emerald-700" : "text-amber-700")}>
                  {signed(rec.freight_excess)}
                </td>
                <td />
              </tr>
            )}
            {rec.not_billed.map((li) => (
              <tr key={li.sku} className="text-slate-400">
                <td className="py-2 pr-3">
                  <div>{li.description}</div>
                  <div className="num text-[11px]">{li.sku}</div>
                </td>
                <td colSpan={3} className="px-2 py-2 text-center text-xs">not on this invoice</td>
                <td className="num px-2 py-2 text-right">{li.po_qty}</td>
                <td className="num px-2 py-2 text-right">{rs(li.po_unit_price)}</td>
                <td className="num px-2 py-2 text-right">{rs(li.po_line_total)}</td>
                <td />
                <td />
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-b-xl border-t border-slate-100 bg-slate-100 text-sm lg:grid-cols-4">
        {[
          ["PO total", rs(rec.po_total)],
          ["Remaining budget", rs(rec.remaining_before)],
          ["This invoice (net of GST)", rs(rec.this_invoice)],
          ["Remaining after", rs(rec.remaining_after)],
          ["PO-priced value", rs(rec.po_priced_value)],
          ["Billed goods value", rs(rec.invoiced_value)],
          ["Total variance", signed(rec.total_variance)],
          ["Allowed tolerance", rs(rec.tolerance)],
        ].map(([k, v]) => (
          <div key={k} className="bg-white px-4 py-2">
            <dt className="text-[11px] uppercase tracking-wide text-slate-400">{k}</dt>
            <dd className={cls("num font-medium", k === "Total variance" && !rec.within_tolerance ? "text-amber-700" : "text-slate-900")}>{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
