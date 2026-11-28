"use client";

import { ChevronDown, Radio, RefreshCw } from "lucide-react";
import { useState } from "react";
import type { StageView, StreamMode } from "@/lib/useRunStream";
import { cls, money, ms } from "@/lib/format";
import { Card, CardHeader, StageIcon } from "./ui";

type Dict = Record<string, unknown>;
const get = (o: unknown, ...path: string[]): unknown =>
  path.reduce<unknown>((acc, k) => (acc && typeof acc === "object" ? (acc as Dict)[k] : undefined), o);
const s = (v: unknown): string => (v === null || v === undefined || v === "" ? "—" : String(v));
const rs = (v: unknown): string => (v === null || v === undefined || v === "" ? "—" : money(String(v)));

/** The 3-5 facts per stage an AP reviewer actually wants to see. */
function keyFacts(name: string, d: Dict | null): [string, string][] {
  if (!d) return [];
  if (d.skipped) return [["Skipped", s(d.skipped)]];
  switch (name) {
    case "INGEST":
      return [
        ["Mode", s(d.extraction_mode)],
        ["Pages", s(d.pages)],
        ["Text chars", s(d.text_chars)],
        ["SHA-256", s(d.file_hash).slice(0, 16) + "…"],
      ];
    case "EXTRACT":
      return [
        ["Engine", `${s(d.engine)} · ${s(d.model)}`],
        ["Fields found", `${s(d.fields_found)} / 13`],
        ["Line items", s(d.line_items)],
        ["Tokens in / out", `${s(get(d, "tokens", "input"))} / ${s(get(d, "tokens", "output"))}`],
      ];
    case "MATH_AUDIT":
      return [
        ["Line sum", rs(d.line_sum)],
        ["Stated subtotal", rs(d.stated_subtotal)],
        ["Computed total", rs(d.computed_total)],
        ["Stated total", rs(d.stated_total)],
        ["Total delta", rs(d.total_delta)],
        ["Tax", d.tax_treatment && d.tax_treatment !== "none" ? `${rs(d.tax_amount)} (${s(d.tax_treatment)}${d.effective_tax_rate_pct ? `, ${s(d.effective_tax_rate_pct)}%` : ""})` : "none"],
      ];
    case "VENDOR_DEDUP":
      return [
        ["Vendor", s(get(d, "vendor", "legal_name"))],
        ["Status", s(get(d, "vendor", "status"))],
        ["Match", `${s(get(d, "vendor_match", "method"))} (${s(get(d, "vendor_match", "score"))})`],
        ["Exact dups", s((get(d, "duplicates", "tier1") as unknown[] | undefined)?.length ?? 0)],
        ["Near dups", s((get(d, "duplicates", "tier2") as unknown[] | undefined)?.length ?? 0)],
      ];
    case "PO_MATCH":
      return [
        ["PO", `${s(get(d, "po", "po_number"))} · ${s(get(d, "po", "method"))}`],
        ["Remaining before → after", `${rs(get(d, "drawdown", "remaining_before"))} → ${rs(get(d, "drawdown", "remaining_after"))}`],
        ["PO ceiling", rs(get(d, "drawdown", "ceiling"))],
        ...(get(d, "drawdown", "net_of_tax") ? ([["Drawn against PO", `${rs(get(d, "drawdown", "this_invoice"))} (net of tax)`]] as [string, string][]) : []),
        ...(get(d, "variance", "bundled") ? ([["Line items", `bundled → matched to ${s(get(d, "variance", "bundled", "matched_against"))}`]] as [string, string][]) : []),
        ["Variance / tolerance", `${rs(get(d, "variance", "total_variance"))} / ${rs(get(d, "variance", "tolerance"))}`],
        ["Learned rules applied", s((get(d, "policy", "applied_rules") as unknown[] | undefined)?.length ?? 0)],
      ];
    case "DECISION":
      return [
        ["Decision", s(d.decision)],
        ["Confidence", s(d.confidence_score)],
        ["PO drawdown", get(d, "po_drawdown", "new_status") ? `${rs(get(d, "po_drawdown", "new_invoiced_to_date"))} (${s(get(d, "po_drawdown", "new_status"))})` : "none"],
        ["Waived by policy", ((d.waived_by_policy as string[] | undefined) ?? []).join(", ") || "none"],
      ];
    default:
      return [];
  }
}

export default function StageStepper({ stages, mode }: { stages: StageView[]; mode: StreamMode }) {
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const total = stages.reduce((acc, st) => acc + (st.duration_ms ?? 0), 0);

  return (
    <Card>
      <CardHeader
        title="Pipeline"
        right={
          <div className="flex items-center gap-3 text-xs text-slate-500">
            {mode === "sse" && (
              <span className="inline-flex items-center gap-1 text-blue-600">
                <Radio className="h-3.5 w-3.5" /> Live (SSE)
              </span>
            )}
            {mode === "polling" && (
              <span className="inline-flex items-center gap-1 text-amber-600">
                <RefreshCw className="h-3.5 w-3.5 animate-spin" /> Polling fallback
              </span>
            )}
            <span className="num">{ms(total)}</span>
          </div>
        }
      />
      <ol className="px-4 py-3">
        {stages.map((st, i) => {
          const facts = keyFacts(st.name, st.detail);
          const issues = st.violations.filter((v) => v.severity !== "INFO");
          const expandable = st.detail !== null;
          const isOpen = open[st.index] ?? (issues.length > 0 && st.status !== "RUNNING");
          return (
            <li key={st.index} className="relative flex gap-3 pb-4 last:pb-0">
              {i < stages.length - 1 && (
                <span
                  className={cls(
                    "absolute left-[9px] top-6 h-[calc(100%-18px)] w-px",
                    st.status === "PENDING" || st.status === "RUNNING" ? "bg-slate-200" : "bg-slate-300",
                  )}
                />
              )}
              <div className={cls("relative z-10 mt-0.5 rounded-full bg-white", st.status === "RUNNING" && "pulse-ring")}>
                <StageIcon status={st.status} />
              </div>
              <div className="min-w-0 flex-1">
                <button
                  className="flex w-full items-start justify-between gap-2 text-left"
                  disabled={!expandable}
                  onClick={() => setOpen((o) => ({ ...o, [st.index]: !isOpen }))}
                >
                  <div>
                    <div className="flex items-center gap-2 text-sm font-medium text-slate-900">
                      <span className="num text-xs text-slate-400">{st.index}</span>
                      {st.label}
                      {issues.length > 0 && (
                        <span className="rounded bg-amber-100 px-1.5 text-[11px] font-medium text-amber-800">
                          {issues.length} issue{issues.length > 1 ? "s" : ""}
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-slate-500">{st.hint}</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <span className="num text-xs text-slate-500">{st.status === "PENDING" ? "" : ms(st.duration_ms)}</span>
                    {expandable && (
                      <ChevronDown className={cls("h-4 w-4 text-slate-400 transition", isOpen && "rotate-180")} />
                    )}
                  </div>
                </button>

                {isOpen && expandable && (
                  <div className="mt-2 space-y-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                    {facts.length > 0 && (
                      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                        {facts.map(([k, v]) => (
                          <div
                            key={k}
                            className={cls("flex justify-between gap-2 border-b border-slate-100 py-0.5", v.length > 22 && "col-span-2")}
                          >
                            <dt className="text-slate-500">{k}</dt>
                            <dd className="num truncate text-right text-slate-800">{v}</dd>
                          </div>
                        ))}
                      </dl>
                    )}
                    {issues.map((v, j) => (
                      <div
                        key={j}
                        className={cls(
                          "rounded-md px-2.5 py-1.5 text-xs",
                          v.severity === "BLOCK" ? "bg-rose-50 text-rose-800" : "bg-amber-50 text-amber-900",
                        )}
                      >
                        <span className="num mr-1.5 font-semibold">{v.code}</span>
                        {v.message}
                      </div>
                    ))}
                    <details>
                      <summary className="cursor-pointer text-[11px] text-slate-500">Raw check detail</summary>
                      <pre className="num mt-1 max-h-64 overflow-auto rounded bg-slate-950 p-2 text-[10.5px] leading-relaxed text-slate-100">
                        {JSON.stringify(st.detail, null, 2)}
                      </pre>
                    </details>
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
