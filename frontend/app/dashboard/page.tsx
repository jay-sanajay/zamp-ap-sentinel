"use client";

import { Download, Eye, FileSpreadsheet, Filter, Gauge, Loader2, RefreshCw, Search, ShieldCheck, Timer, TriangleAlert, FileStack } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { RESET_EVENT } from "@/components/Sidebar";
import { Button, Card, Empty, ErrorNote, PageHeader, StatusPill } from "@/components/ui";
import { api, type Metrics, type RunSummary } from "@/lib/api";
import { cls, downloadBlob, downloadJson, money, ms, inr, when } from "@/lib/format";

const FILTERS = ["ALL", "APPROVED", "NEEDS_REVIEW", "REJECTED", "PROCESSING"] as const;

export default function Dashboard() {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("ALL");
  const [query, setQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [m, r] = await Promise.all([api.metrics(), api.runs()]);
      setMetrics(m);
      setRuns(r);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    window.addEventListener(RESET_EVENT, load);
    return () => window.removeEventListener(RESET_EVENT, load);
  }, [load]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return runs.filter(
      (r) =>
        (filter === "ALL" || r.status === filter) &&
        (!q ||
          [r.vendor_name, r.invoice_number, r.matched_po_number, r.filename]
            .filter(Boolean)
            .some((v) => String(v).toLowerCase().includes(q))),
    );
  }, [runs, filter, query]);

  const exceptions = metrics ? (metrics.by_status.NEEDS_REVIEW ?? 0) + (metrics.by_status.REJECTED ?? 0) : 0;

  async function exportErp() {
    setExporting(true);
    try {
      downloadBlob(`ap_sentinel_erp_batch_${new Date().toISOString().slice(0, 10)}.csv`, await api.erpCsv());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setExporting(false);
    }
  }

  async function exportRun(id: number) {
    try {
      const detail = await api.run(id);
      downloadJson(`ap-sentinel-run-${id}-audit.json`, detail);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <>
      <PageHeader
        title="AP Dashboard"
        subtitle="ROI and a complete audit history of every invoice decision."
        right={
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="primary" onClick={exportErp} disabled={exporting || !metrics?.by_status.APPROVED}>
              {exporting ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSpreadsheet className="h-4 w-4" />}
              Export Approved for ERP (CSV)
            </Button>
            <Button onClick={load} disabled={loading}>
              <RefreshCw className={cls("h-4 w-4", loading && "animate-spin")} /> Refresh
            </Button>
          </div>
        }
      />
      <ErrorNote message={error} />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Kpi icon={<FileStack className="h-4 w-4" />} label="Total Processed" value={metrics ? String(metrics.total_runs) : "—"}
          sub={metrics ? `${metrics.in_progress} in progress` : undefined} />
        <Kpi icon={<Gauge className="h-4 w-4" />} label="Auto-Approval Rate" value={metrics ? `${metrics.auto_approval_rate_pct}%` : "—"}
          sub="approved with no human touch" />
        <Kpi icon={<TriangleAlert className="h-4 w-4" />} label="Exceptions Caught" value={metrics ? String(exceptions) : "—"}
          sub={metrics ? `${metrics.by_status.NEEDS_REVIEW ?? 0} review · ${metrics.by_status.REJECTED ?? 0} rejected` : undefined} />
        <Kpi icon={<ShieldCheck className="h-4 w-4" />} label="Rupees Protected" value={metrics ? inr(metrics.amount_protected) : "—"}
          sub="held, rejected or over-billing caught" tone="emerald" />
        <Kpi icon={<Timer className="h-4 w-4" />} label="Avg Latency" value={metrics ? ms(metrics.avg_latency_ms) : "—"}
          sub={metrics ? `${metrics.estimated_hours_saved} h of AP time saved` : undefined} />
      </div>
      {metrics && (
        <div className="mt-2 text-right text-xs text-slate-500">
          LLM: <span className="font-medium text-emerald-700">{metrics.billing_tier}</span> · actual spend{" "}
          <span className="num">{inr(metrics.actual_llm_spend_inr)}</span> · est. paid equivalent{" "}
          <span className="num">{inr(metrics.estimated_paid_equivalent_inr)}</span>
        </div>
      )}

      <Card className="mt-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="flex items-center gap-1.5">
            <Filter className="mr-1 h-4 w-4 text-slate-400" />
            {FILTERS.map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={cls(
                  "rounded-md px-2.5 py-1 text-xs font-medium transition",
                  filter === f ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100",
                )}
              >
                {f === "ALL" ? "All" : f.replace("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}
                <span className="num ml-1 opacity-60">
                  {f === "ALL" ? runs.length : runs.filter((r) => r.status === f).length}
                </span>
              </button>
            ))}
          </div>
          <div className="relative">
            <Search className="absolute left-2.5 top-2 h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search vendor, invoice, PO"
              className="w-64 rounded-lg border border-slate-200 py-1.5 pl-8 pr-3 text-sm focus:border-slate-400 focus:outline-none"
            />
          </div>
        </div>

        {shown.length === 0 ? (
          <Empty>No runs match. Process an invoice from Run Invoice.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-3 py-2.5 font-medium">Run</th>
                  <th className="px-3 py-2.5 font-medium">Status</th>
                  <th className="px-3 py-2.5 font-medium">Vendor</th>
                  <th className="px-3 py-2.5 font-medium">Invoice #</th>
                  <th className="px-3 py-2.5 text-right font-medium">Amount</th>
                  <th className="px-3 py-2.5 font-medium">Matched PO</th>
                  <th className="px-3 py-2.5 text-right font-medium">Variance</th>
                  <th className="hidden px-3 py-2.5 text-right font-medium 2xl:table-cell">Run time</th>
                  <th className="hidden px-3 py-2.5 font-medium 2xl:table-cell">When</th>
                  <th className="sticky right-0 bg-slate-50 px-3 py-2.5" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shown.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/60">
                    <td className="num px-3 py-2.5 text-xs text-slate-500">#{r.id}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <StatusPill status={r.status} />
                        {r.auto_decided === false && <span className="text-[10px] text-slate-400">HITL</span>}
                        {r.superseded_by !== null && (
                          <span className="whitespace-nowrap text-[10px] text-slate-400" title="Replaced by a re-run; not counted in the figures above">
                            re-run as #{r.superseded_by}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="max-w-[150px] truncate 2xl:max-w-[200px] px-3 py-2.5 text-slate-800">{r.vendor_name ?? "—"}</td>
                    <td className="num whitespace-nowrap px-3 py-2.5 text-slate-700">{r.invoice_number ?? "—"}</td>
                    <td className="num px-3 py-2.5 text-right text-slate-900">{money(r.grand_total, r.currency)}</td>
                    <td className="num px-3 py-2.5 text-slate-700">{r.matched_po_number ?? "—"}</td>
                    <td
                      className={cls(
                        "num px-3 py-2.5 text-right",
                        r.variance && r.variance !== "0.00" ? "text-amber-700" : "text-slate-400",
                      )}
                    >
                      {r.variance ? money(r.variance) : "—"}
                    </td>
                    <td className="num hidden px-3 py-2.5 text-right text-slate-600 2xl:table-cell">{ms(r.processing_time_ms)}</td>
                    <td className="hidden whitespace-nowrap px-3 py-2.5 text-xs text-slate-500 2xl:table-cell">{when(r.uploaded_at)}</td>
                    <td className="sticky right-0 bg-white px-3 py-2.5">
                      <div className="flex justify-end gap-1">
                        <Link
                          href={`/?run=${r.id}`}
                          title="Inspect Run: reopen the full 6-stage audit trail"
                          className="inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-1 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-200 hover:bg-slate-100"
                        >
                          <Eye className="h-3.5 w-3.5" /> Inspect
                        </Link>
                        <button
                          onClick={() => exportRun(r.id)}
                          title="Export Audit JSON"
                          aria-label="Export Audit JSON"
                          className="inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-1 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-200 hover:bg-slate-100"
                        >
                          <Download className="h-3.5 w-3.5" /> Audit JSON
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}

function Kpi({ icon, label, value, sub, tone }: { icon: React.ReactNode; label: string; value: string; sub?: string; tone?: "emerald" }) {
  return (
    <Card className="px-4 py-4">
      <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
        <span className="text-slate-400">{icon}</span>
        {label}
      </div>
      <div
        className={cls("num mt-2 font-semibold tracking-tight", value.length > 11 ? "text-lg 2xl:text-2xl" : "text-2xl",
          tone === "emerald" ? "text-emerald-700" : "text-slate-900")}
      >
        {value}
      </div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </Card>
  );
}
