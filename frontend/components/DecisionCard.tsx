"use client";

import { Clock, Coins, FileSearch, Gauge, Loader2, Mail, Receipt } from "lucide-react";
import type { RunDetail, Violation } from "@/lib/api";
import type { CompleteEvent } from "@/lib/useRunStream";
import { cls, money, ms, inr } from "@/lib/format";
import { Card, StatusPill } from "./ui";

export default function DecisionCard({ complete, run }: { complete: CompleteEvent | null; run: RunDetail | null }) {
  const status = run?.status && run.status !== "PROCESSING" ? run.status : complete?.status;
  const summary = run?.decision_summary ?? complete?.decision_summary;
  const violations: Violation[] = (run?.rule_violations ?? complete?.violations ?? []).filter((v) => v.severity !== "INFO");
  const cost = run?.total_cost_inr ?? complete?.total_cost_inr ?? null;
  const tier = run?.billing_tier ?? complete?.billing_tier ?? "Free Tier";
  const latency = run?.processing_time_ms ?? complete?.processing_time_ms ?? null;

  if (!status) {
    return (
      <Card className="flex items-center gap-3 px-5 py-5">
        <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
        <div>
          <div className="text-sm font-medium text-slate-900">Processing invoice…</div>
          <div className="text-xs text-slate-500">Each stage streams in on the right as it completes.</div>
        </div>
      </Card>
    );
  }

  const accent =
    status === "APPROVED" ? "border-l-emerald-500" : status === "NEEDS_REVIEW" ? "border-l-amber-500" : "border-l-rose-500";

  return (
    <Card className={cls("border-l-4 px-5 py-4", accent)}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-3">
            <StatusPill status={status} size="lg" />
            {run && (
              <div className="text-sm text-slate-600">
                <span className="font-medium text-slate-900">{run.extracted_data?.vendor_name ?? "Unknown vendor"}</span>
                <span className="mx-1.5 text-slate-300">·</span>
                <span className="num">{run.invoice_number ?? "no invoice #"}</span>
                <span className="mx-1.5 text-slate-300">·</span>
                <span className="num font-medium text-slate-900">{money(run.grand_total, run.currency)}</span>
              </div>
            )}
            {run?.auto_decided === false && (
              <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600" title="The explanation below is the automated assessment before human review">
                Human decision by {run.resolved_by} · explanation reflects the automated assessment
              </span>
            )}
          </div>
          {run?.intake?.channel === "email" && (
            <div className="mt-2 inline-flex max-w-full items-center gap-1.5 rounded-md bg-fuchsia-50 px-2 py-1 text-xs text-fuchsia-800 ring-1 ring-inset ring-fuchsia-200">
              <Mail className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">
                Received by email from <span className="font-medium">{run.intake.from}</span>
                {run.intake.subject ? <> · &ldquo;{run.intake.subject}&rdquo;</> : null}
                {run.intake.attachment ? <> · {run.intake.attachment}</> : null}
                {(run.intake.attachments_total ?? 1) > 1 ? <> ({run.intake.attachment_index} of {run.intake.attachments_total})</> : null}
              </span>
            </div>
          )}
          <p className="mt-3 max-w-4xl text-[15px] leading-relaxed text-slate-700">{summary}</p>
          {violations.some((v) => v.code === "UNKNOWN_VENDOR") && (
            <p className="mt-2 max-w-4xl rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
              Expected for your own PDFs: this vendor is not in the demo vendor master (Apex Industrial, BlueRiver
              Logistics, Cobalt Cloud, Northfield Office Interiors, and the suspended Meridian Trade Partners), so the system refuses to pay it. In production the vendor
              master syncs from the ERP. Use the Quick Demo Samples to see approvals and reviews.
            </p>
          )}
          {violations.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {violations.map((v, i) => (
                <span
                  key={i}
                  title={v.message}
                  className={cls(
                    "num rounded px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset",
                    v.severity === "BLOCK" ? "bg-rose-50 text-rose-700 ring-rose-200" : "bg-amber-50 text-amber-800 ring-amber-200",
                  )}
                >
                  {v.code}
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="grid shrink-0 grid-cols-2 gap-x-6 gap-y-2 text-sm">
          <Metric icon={<Clock className="h-3.5 w-3.5" />} label="Latency" value={ms(latency)} />
          <Metric
            icon={<Gauge className="h-3.5 w-3.5" />}
            label="Confidence"
            value={run?.confidence_score ?? complete?.confidence_score ? `${run?.confidence_score ?? complete?.confidence_score}%` : "—"}
          />
          <Metric
            icon={<Receipt className="h-3.5 w-3.5" />}
            label="Matched PO"
            value={run?.matched_po_number ?? complete?.matched_po_number ?? "none"}
          />
          <Metric
            icon={<FileSearch className="h-3.5 w-3.5" />}
            label="Extraction"
            value={run?.extraction_mode === "VISION_OCR" ? "Vision OCR" : run?.extraction_mode ? "Text native" : "—"}
          />
          <div className="col-span-2 mt-1 inline-flex items-center gap-2 rounded-lg bg-emerald-50 px-2.5 py-1.5 ring-1 ring-inset ring-emerald-200">
            <Coins className="h-3.5 w-3.5 text-emerald-700" />
            <span className="text-xs font-semibold text-emerald-800">{tier}</span>
            <span className="text-xs text-emerald-700">
              est. paid equiv. <span className="num">{inr(cost)}</span>
            </span>
          </div>
        </div>
      </div>
    </Card>
  );
}

function Metric({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div>
      <div className="flex items-center gap-1 text-[11px] uppercase tracking-wide text-slate-400">
        {icon}
        {label}
      </div>
      <div className="num text-slate-900">{value}</div>
    </div>
  );
}
