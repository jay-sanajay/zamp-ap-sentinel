"use client";

import { Loader2, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, type PurchaseOrder, type Vendor } from "@/lib/api";
import { money } from "@/lib/format";
import { Button, ErrorNote } from "./ui";

const INPUT = "w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-sm focus:border-slate-400 focus:outline-none";

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-6">
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-2xl rounded-xl bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-400 hover:bg-slate-100">
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

function Field({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <label className={className}>
      <span className="mb-1 block text-xs font-medium text-slate-600">{label}</span>
      {children}
    </label>
  );
}

function Actions({ busy, label, onClose }: { busy: boolean; label: string; onClose: () => void }) {
  return (
    <div className="flex justify-end gap-2 pt-1">
      <Button onClick={onClose}>Cancel</Button>
      <Button type="submit" variant="primary" disabled={busy}>
        {busy && <Loader2 className="h-4 w-4 animate-spin" />} {label}
      </Button>
    </div>
  );
}

function useSubmit<T>(action: () => Promise<T>, done: (value: T) => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      done(await action());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, submit };
}

export function VendorModal({ onClose, onCreated }: { onClose: () => void; onCreated: (v: Vendor) => void }) {
  const [f, setF] = useState({ legal_name: "", tax_id: "", bank_last4: "", aliases: "", terms: "30", status: "APPROVED" });
  const field = (key: keyof typeof f) => ({
    value: f[key],
    onChange: (e: { target: { value: string } }) => setF((old) => ({ ...old, [key]: e.target.value })),
  });
  const { busy, error, submit } = useSubmit(
    () =>
      api.createVendor({
        legal_name: f.legal_name,
        tax_id: f.tax_id,
        bank_last4: f.bank_last4,
        status: f.status as "APPROVED" | "SUSPENDED",
        aliases: f.aliases.split(",").map((a) => a.trim()).filter(Boolean),
        payment_terms_days: Number(f.terms) || 0,
      }),
    onCreated,
  );

  return (
    <Modal title="Add vendor" onClose={onClose}>
      <form onSubmit={submit} className="grid grid-cols-2 gap-3 p-5">
        <Field label="Legal name" className="col-span-2">
          <input {...field("legal_name")} required minLength={3} autoFocus placeholder="Sahyadri Components Pvt. Ltd." className={INPUT} />
        </Field>
        <Field label="GSTIN / tax ID">
          <input {...field("tax_id")} required minLength={5} placeholder="27AAKCS1234F1Z5" className={`num ${INPUT}`} />
        </Field>
        <Field label="Bank account, last 4 digits">
          <input {...field("bank_last4")} required pattern="\d{4}" maxLength={4} inputMode="numeric" placeholder="5512" className={`num ${INPUT}`} />
        </Field>
        <Field label="Aliases (comma separated, optional)" className="col-span-2">
          <input {...field("aliases")} placeholder="Sahyadri Components" className={INPUT} />
        </Field>
        <Field label="Payment terms (days)">
          <input {...field("terms")} type="number" min={0} max={365} className={`num ${INPUT}`} />
        </Field>
        <Field label="Status">
          <select {...field("status")} className={INPUT}>
            <option value="APPROVED">Approved</option>
            <option value="SUSPENDED">Suspended</option>
          </select>
        </Field>
        <p className="col-span-2 text-xs text-slate-500">Tolerance starts at the default: the smaller of 2% and ₹8,000.</p>
        <div className="col-span-2 space-y-3">
          <ErrorNote message={error} />
          <Actions busy={busy} label="Add vendor" onClose={onClose} />
        </div>
      </form>
    </Modal>
  );
}

interface Line {
  key: number;
  sku: string;
  description: string;
  qty: string;
  unit_price: string;
}

const blankLine = (key: number): Line => ({ key, sku: "", description: "", qty: "1", unit_price: "" });

/** Exact preview of qty x price using integers (hundredths); the server recomputes in Decimal. */
function toMinor(v: string): bigint | null {
  const m = /^(\d{1,10})(?:\.(\d{1,2}))?$/.exec(v.trim());
  return m ? BigInt(m[1]) * BigInt(100) + BigInt((m[2] ?? "").padEnd(2, "0")) : null;
}

function preview(lines: Line[]): string {
  let total = BigInt(0);
  for (const l of lines) {
    const q = toMinor(l.qty);
    const p = toMinor(l.unit_price);
    if (q !== null && p !== null) total += (q * p + BigInt(50)) / BigInt(100);
  }
  return `${total / BigInt(100)}.${String(total % BigInt(100)).padStart(2, "0")}`;
}

function nextPoNumber(existing: string[]): string {
  const used = existing.map((p) => Number(/^PO-2026-(\d+)$/.exec(p)?.[1] ?? 0));
  return `PO-2026-${Math.max(2000, ...used) + 1}`;
}

export function PoModal({
  vendors,
  existing,
  onClose,
  onCreated,
}: {
  vendors: Vendor[];
  existing: string[];
  onClose: () => void;
  onCreated: (po: PurchaseOrder) => void;
}) {
  // Default to the most recently added vendor that can actually be paid.
  const newest = [...vendors].sort((a, b) => b.id - a.id).find((v) => v.status === "APPROVED") ?? vendors[0];
  const [number, setNumber] = useState(() => nextPoNumber(existing));
  const [vendorId, setVendorId] = useState(newest?.id ?? 0);
  const [expiry, setExpiry] = useState("");
  const [lines, setLines] = useState<Line[]>([blankLine(1)]);
  const change = (key: number, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const { busy, error, submit } = useSubmit(
    () =>
      api.createPo({
        po_number: number,
        vendor_id: vendorId,
        expiry_date: expiry || undefined,
        line_items: lines.map((l) => ({
          sku: l.sku.trim() || undefined, description: l.description, qty: l.qty.trim(), unit_price: l.unit_price.trim(),
        })),
      }),
    onCreated,
  );

  return (
    <Modal title="Create purchase order" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3 p-5">
        <div className="grid grid-cols-3 gap-3">
          <Field label="PO number">
            <input value={number} onChange={(e) => setNumber(e.target.value)} required className={`num ${INPUT}`} />
          </Field>
          <Field label="Vendor">
            <select value={vendorId} onChange={(e) => setVendorId(Number(e.target.value))} className={INPUT}>
              {vendors.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.legal_name}
                  {v.status === "SUSPENDED" ? " (suspended)" : ""}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Expires (default 1 year)">
            <input type="date" value={expiry} onChange={(e) => setExpiry(e.target.value)} className={INPUT} />
          </Field>
        </div>
        <div className="space-y-2">
          <div className="grid grid-cols-[7rem_1fr_5rem_8rem_2rem] gap-2 text-xs font-medium text-slate-600">
            <span>SKU (optional)</span>
            <span>Description</span>
            <span>Qty</span>
            <span>Unit price (₹)</span>
          </div>
          {lines.map((l) => (
            <div key={l.key} className="grid grid-cols-[7rem_1fr_5rem_8rem_2rem] gap-2">
              <input aria-label="SKU" value={l.sku} onChange={(e) => change(l.key, { sku: e.target.value })} className={`num ${INPUT}`} />
              <input aria-label="Description" value={l.description} required onChange={(e) => change(l.key, { description: e.target.value })} className={INPUT} />
              <input aria-label="Quantity" value={l.qty} required inputMode="decimal" pattern="\d+(\.\d{1,2})?" title="Digits only, up to 2 decimals" onChange={(e) => change(l.key, { qty: e.target.value })} className={`num ${INPUT}`} />
              <input aria-label="Unit price" value={l.unit_price} required inputMode="decimal" pattern="\d+(\.\d{1,2})?" title="Digits only, up to 2 decimals, no commas" onChange={(e) => change(l.key, { unit_price: e.target.value })} className={`num ${INPUT}`} />
              <button
                type="button"
                aria-label="Remove line"
                disabled={lines.length === 1}
                onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}
                className="rounded text-slate-400 hover:text-rose-600 disabled:opacity-30"
              >
                <Trash2 className="mx-auto h-4 w-4" />
              </button>
            </div>
          ))}
          <div className="flex items-center justify-between">
            <Button
              variant="ghost"
              disabled={lines.length >= 12}
              onClick={() => setLines((ls) => [...ls, blankLine(Math.max(...ls.map((x) => x.key)) + 1)])}
            >
              <Plus className="h-4 w-4" /> Add line
            </Button>
            <div className="text-sm text-slate-600">
              PO total <span className="num font-semibold text-slate-900">{money(preview(lines))}</span>
            </div>
          </div>
        </div>
        <ErrorNote message={error} />
        <Actions busy={busy} label="Create PO" onClose={onClose} />
      </form>
    </Modal>
  );
}
