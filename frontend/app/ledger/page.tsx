"use client";

import { Building2, CheckCircle2, ChevronRight, Download, FileSpreadsheet, Plus, Receipt, RefreshCw } from "lucide-react";
import { Fragment, useCallback, useEffect, useState } from "react";
import { PoModal, VendorModal } from "@/components/LedgerModals";
import { RESET_EVENT } from "@/components/Sidebar";
import { Button, Card, CardHeader, ErrorNote, PageHeader, StatusPill } from "@/components/ui";
import { api, type PurchaseOrder, type Vendor } from "@/lib/api";
import { cls, money, ratio } from "@/lib/format";

/** The PO dataset as a spreadsheet, one row per PO line: what an AP clerk would match invoices against. */
function downloadPoCsv(pos: PurchaseOrder[]) {
  const esc = (v: unknown) => {
    const t = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  const header = ["po_number", "vendor", "vendor_status", "po_status", "currency", "po_total", "invoiced_to_date",
    "remaining", "issue_date", "expiry_date", "line_sku", "line_description", "line_qty", "line_unit_price", "line_total"];
  const rows = pos.flatMap((po) =>
    (po.line_items.length ? po.line_items : [null]).map((li) => [
      po.po_number, po.vendor.legal_name, po.vendor.status, po.status, po.currency, po.total_amount,
      po.invoiced_amount_to_date, po.remaining_amount, po.issue_date, po.expiry_date,
      li?.sku, li?.description, li?.qty, li?.unit_price, li?.total,
    ]),
  );
  const csv = [header, ...rows].map((r) => r.map(esc).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `po_dataset_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function Ledger() {
  const [pos, setPos] = useState<PurchaseOrder[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [modal, setModal] = useState<"vendor" | "po" | null>(null);
  const [added, setAdded] = useState<{ message: string; po?: string } | null>(null);
  const closeModal = useCallback(() => setModal(null), []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [p, v] = await Promise.all([api.pos(), api.vendors()]);
      setPos(p);
      setVendors(v);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const onReset = () => {
      setAdded(null);
      setModal(null);
      load();
    };
    window.addEventListener(RESET_EVENT, onReset);
    return () => window.removeEventListener(RESET_EVENT, onReset);
  }, [load]);

  return (
    <>
      <PageHeader
        title="Procurement Ledger"
        subtitle="Live PO balances (every approval draws down atomically) and the approved vendor master."
        right={
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="primary" onClick={() => setModal("vendor")}>
              <Plus className="h-4 w-4" /> Add Vendor
            </Button>
            <Button variant="primary" onClick={() => setModal("po")} disabled={vendors.length === 0}>
              <Plus className="h-4 w-4" /> Create PO
            </Button>
            <Button onClick={() => downloadPoCsv(pos)} disabled={pos.length === 0}>
              <FileSpreadsheet className="h-4 w-4" /> PO dataset (CSV)
            </Button>
            <Button onClick={load} disabled={loading}>
              <RefreshCw className={cls("h-4 w-4", loading && "animate-spin")} /> Refresh
            </Button>
          </div>
        }
      />
      <ErrorNote message={error} />
      {added && (
        <div role="status" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          {added.message}
          {added.po && (
            <a
              href={api.sampleInvoiceUrl(added.po)}
              className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1 text-xs font-medium ring-1 ring-inset ring-emerald-300 hover:bg-emerald-100"
            >
              <Download className="h-3.5 w-3.5" /> Download a matching test invoice (PDF)
            </a>
          )}
        </div>
      )}
      {modal === "vendor" && (
        <VendorModal
          onClose={closeModal}
          onCreated={(v) => {
            setModal(null);
            // Show it at once: "Create PO" must offer this vendor even before the reload returns.
            setVendors((old) => [...old.filter((x) => x.id !== v.id), v]);
            setAdded({ message: `Vendor ${v.legal_name} added. Create a PO for it next.` });
            load();
          }}
        />
      )}
      {modal === "po" && (
        <PoModal
          vendors={vendors}
          existing={pos.map((p) => p.po_number)}
          onClose={closeModal}
          onCreated={(po) => {
            setModal(null);
            setAdded({ message: `${po.po_number} created for ${po.vendor.legal_name} (${money(po.total_amount, po.currency)}).`, po: po.po_number });
            load();
          }}
        />
      )}

      <Card>
        <CardHeader title="Purchase orders" icon={<Receipt className="h-4 w-4 text-slate-500" />} />
        <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              <th className="w-8 px-3 py-2.5" />
              <th className="px-3 py-2.5 font-medium">PO</th>
              <th className="px-3 py-2.5 font-medium">Vendor</th>
              <th className="px-3 py-2.5 font-medium">Status</th>
              <th className="w-[30%] px-3 py-2.5 font-medium">Drawdown</th>
              <th className="px-3 py-2.5 text-right font-medium">Invoiced</th>
              <th className="px-3 py-2.5 text-right font-medium">Total</th>
              <th className="px-3 py-2.5 text-right font-medium">Remaining</th>
              <th className="px-3 py-2.5 font-medium">Expires</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {pos.map((po) => {
              const pct = ratio(po.invoiced_amount_to_date, po.total_amount);
              const isOpen = !!open[po.id];
              return (
                <Fragment key={po.id}>
                  <tr className="cursor-pointer hover:bg-slate-50/60" onClick={() => setOpen((o) => ({ ...o, [po.id]: !isOpen }))}>
                    <td className="px-3 py-3">
                      <ChevronRight className={cls("h-4 w-4 text-slate-400 transition", isOpen && "rotate-90")} />
                    </td>
                    <td className="num px-3 py-3 font-medium text-slate-900">{po.po_number}</td>
                    <td className="min-w-[170px] px-3 py-3 text-slate-700">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        {po.vendor.legal_name}
                        {po.vendor.status === "SUSPENDED" && (
                          <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-700 ring-1 ring-inset ring-rose-200">
                            suspended
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <StatusPill status={po.status} />
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-24 shrink-0 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className={cls(
                              "h-full rounded-full transition-all duration-700",
                              pct >= 1 ? "bg-emerald-500" : pct >= 0.9 ? "bg-amber-500" : "bg-blue-500",
                            )}
                            style={{ width: `${Math.round(pct * 100)}%` }}
                          />
                        </div>
                        <span className="num w-10 text-right text-xs text-slate-600">{Math.round(pct * 100)}%</span>
                      </div>
                    </td>
                    <td className="num px-3 py-3 text-right">{money(po.invoiced_amount_to_date)}</td>
                    <td className="num whitespace-nowrap px-3 py-3 text-right">{money(po.total_amount, po.currency)}</td>
                    <td className="num px-3 py-3 text-right font-medium">{money(po.remaining_amount)}</td>
                    <td className="num px-3 py-3 text-xs text-slate-500">{po.expiry_date}</td>
                  </tr>
                  {isOpen && (
                    <tr className="bg-slate-50/60">
                      <td />
                      <td colSpan={8} className="px-4 pb-3">
                        <table className="w-full text-xs">
                          <thead className="text-left text-slate-500">
                            <tr>
                              <th className="py-1 font-medium">SKU</th>
                              <th className="py-1 font-medium">Description</th>
                              <th className="py-1 text-right font-medium">Qty</th>
                              <th className="py-1 text-right font-medium">Unit price</th>
                              <th className="py-1 text-right font-medium">Line total</th>
                            </tr>
                          </thead>
                          <tbody>
                            {po.line_items.map((li) => (
                              <tr key={li.sku} className="border-t border-slate-200/70">
                                <td className="num py-1 text-slate-600">{li.sku}</td>
                                <td className="py-1 text-slate-800">{li.description}</td>
                                <td className="num py-1 text-right">{li.qty}</td>
                                <td className="num py-1 text-right">{money(li.unit_price)}</td>
                                <td className="num py-1 text-right">{money(li.total)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
        </div>
      </Card>

      <Card className="mt-5">
        <CardHeader title="Vendor master" icon={<Building2 className="h-4 w-4 text-slate-500" />} />
        <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              <th className="px-4 py-2.5 font-medium">Vendor</th>
              <th className="px-4 py-2.5 font-medium">Status</th>
              <th className="px-4 py-2.5 font-medium">Aliases</th>
              <th className="px-4 py-2.5 font-medium">GSTIN</th>
              <th className="px-4 py-2.5 font-medium">Bank</th>
              <th className="px-4 py-2.5 text-right font-medium">Terms</th>
              <th className="px-4 py-2.5 text-right font-medium">Tolerance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {vendors.map((v) => (
              <tr key={v.id}>
                <td className="px-4 py-3 font-medium text-slate-900">{v.legal_name}</td>
                <td className="px-4 py-3">
                  <StatusPill status={v.status} />
                </td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap gap-1">
                    {v.aliases.map((a) => (
                      <span key={a} className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                        {a}
                      </span>
                    ))}
                  </div>
                </td>
                <td className="num px-4 py-3 text-slate-600">{v.tax_id}</td>
                <td className="num px-4 py-3 text-slate-600">•••• {v.bank_last4}</td>
                <td className="num px-4 py-3 text-right text-slate-600">Net {v.payment_terms_days}</td>
                <td className="num px-4 py-3 text-right text-slate-600">
                  {v.default_tolerance_pct}% / {money(v.default_tolerance_abs)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </Card>
    </>
  );
}
