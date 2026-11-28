export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export type RunStatus = "PROCESSING" | "APPROVED" | "NEEDS_REVIEW" | "REJECTED";
export type StageStatus = "PENDING" | "RUNNING" | "PASSED" | "WARNING" | "FAILED";
export type Money = string; // exact decimal string from the API, never a float

export interface Violation {
  code: string;
  severity: "BLOCK" | "REVIEW" | "INFO";
  stage: string;
  message: string;
  expected: string | null;
  actual: string | null;
  delta: string | null;
}

export interface RunSummary {
  id: number;
  filename: string;
  uploaded_at: string;
  status: RunStatus;
  vendor_id: number | null;
  vendor_name: string | null;
  invoice_number: string | null;
  grand_total: Money | null;
  currency: string | null;
  matched_po_number: string | null;
  confidence_score: Money | null;
  extraction_mode: "TEXT_NATIVE" | "VISION_OCR" | null;
  processing_time_ms: number | null;
  total_cost_inr: Money | null;
  billing_tier: string;
  auto_decided: boolean | null;
  violation_count: number;
  variance: Money | null;
  intake?: Intake;
  superseded_by: number | null;
}

export interface Intake {
  channel: "upload" | "sample" | "email";
  rerun_of?: number;
  from?: string;
  from_name?: string;
  subject?: string;
  date?: string | null;
  attachment?: string;
  attachment_index?: number;
  attachments_total?: number;
  skipped?: string[];
}

export interface StageRecord {
  stage_index: number;
  stage_name: string;
  status: StageStatus;
  detail: Record<string, unknown> | null;
  duration_ms: number | null;
  created_at?: string;
}

export interface ExtractedLine {
  sku: string | null;
  description: string;
  qty: string | null;
  unit_price: string | null;
  total: string | null;
}

export interface ExtractedData {
  vendor_name?: string | null;
  vendor_tax_id?: string | null;
  bank_last4?: string | null;
  invoice_number?: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  po_number?: string | null;
  currency?: string | null;
  line_items?: ExtractedLine[];
  subtotal?: string | null;
  tax_amount?: string | null;
  shipping_freight?: string | null;
  grand_total?: string | null;
  field_confidence?: Record<string, number>;
  [k: string]: unknown;
}

export interface RunDetail extends RunSummary {
  has_pdf?: boolean;
  file_hash: string;
  decision_summary: string | null;
  extracted_data: ExtractedData | null;
  math_audit: Record<string, unknown> | null;
  rule_violations: Violation[];
  drafted_action_email: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  resolution_note: string | null;
  reconciliation: Reconciliation | null;
  stages: StageRecord[];
}

export interface ReconLine {
  line: number;
  sku: string | null;
  description: string | null;
  invoice_qty: string | null;
  invoice_unit_price: Money | null;
  invoice_total: Money | null;
  po_sku: string | null;
  po_qty: string | null;
  po_unit_price: Money | null;
  po_line_total: Money | null;
  expected: Money | null;
  variance: Money | null;
  status: "MATCH" | "PRICE_OVER" | "PRICE_UNDER" | "QTY_OVER" | "NOT_ON_PO" | "BUNDLED" | "TAX_INCLUDED";
  note: string;
}

export interface Reconciliation {
  po_number: string;
  currency: string;
  match_method: string | null;
  po_total: Money;
  remaining_before: Money;
  this_invoice: Money | null;
  remaining_after: Money | null;
  lines: ReconLine[];
  not_billed: { sku: string; description: string; po_qty: string; po_unit_price: Money; po_line_total: Money }[];
  freight: Money;
  freight_allowance: Money;
  freight_excess: Money;
  po_priced_value: Money;
  invoiced_value: Money;
  total_variance: Money;
  tolerance: Money;
  within_tolerance: boolean;
  flags: { kind: string; label: string; amount: Money | null; severity: "OK" | "INFO" | "REVIEW" | "BLOCK" }[];
}

export interface NewVendor {
  legal_name: string;
  tax_id: string;
  bank_last4: string;
  status: "APPROVED" | "SUSPENDED";
  aliases: string[];
  payment_terms_days: number;
}

export interface NewPurchaseOrder {
  po_number: string;
  vendor_id: number;
  expiry_date?: string;
  line_items: { sku?: string; description: string; qty: string; unit_price: string }[];
}

export interface Sample {
  name: string;
  label: string;
  highlight: boolean;
  tag: string | null;
  expected: string | null;
  scenario: string | null;
  bytes: number;
}

export interface Metrics {
  total_runs: number;
  in_progress: number;
  by_status: Record<string, number>;
  amount_protected: Money;
  auto_approval_rate_pct: Money;
  avg_latency_ms: number | null;
  estimated_hours_saved: Money;
  billing_tier: string;
  actual_llm_spend_inr: Money;
  estimated_paid_equivalent_inr: Money;
  avg_paid_equivalent_per_invoice_inr: Money | null;
}

export interface POLine {
  sku: string;
  description: string;
  qty: string;
  unit_price: Money;
  total: Money;
}

export interface PurchaseOrder {
  id: number;
  po_number: string;
  vendor_id: number;
  vendor: { id: number; legal_name: string; status: "APPROVED" | "SUSPENDED" };
  currency: string;
  total_amount: Money;
  invoiced_amount_to_date: Money;
  remaining_amount: Money;
  status: "OPEN" | "PARTIALLY_INVOICED" | "CLOSED";
  line_items: POLine[];
  issue_date: string;
  expiry_date: string;
}

export interface Vendor {
  id: number;
  legal_name: string;
  aliases: string[];
  tax_id: string;
  bank_last4: string;
  status: "APPROVED" | "SUSPENDED";
  payment_terms_days: number;
  default_tolerance_pct: Money;
  default_tolerance_abs: Money;
}

export interface Policy {
  id: number;
  vendor_id: number | null;
  rule_text: string;
  structured_override: Record<string, unknown> | null;
  created_by: string;
  active: boolean;
  created_at: string;
}

export interface Health {
  status: string;
  llm_engine: string;
  llm_provider: string;
  billing_tier: string;
  models: Record<string, string>;
}

export interface ResolveBody {
  action: "APPROVE" | "REJECT";
  reviewer?: string;
  note?: string;
  policy_rule?: string;
  policy_scope?: "VENDOR" | "GLOBAL";
}

// ---------------------------------------------------------------- connection state
// Render free instances sleep when idle; the first request after a nap can take 30-60 s or return
// 502/503 while the dyno boots. GETs retry with backoff and the UI shows a "waking up" banner.

export type Connection = "unknown" | "online" | "waking" | "offline";
type Listener = (c: Connection, info: { since: number | null; lastError: string | null }) => void;

let connection: Connection = "unknown";
let wakingSince: number | null = null;
let lastError: string | null = null;
const listeners = new Set<Listener>();

function setConnection(c: Connection, err: string | null = null) {
  if (c === "waking" && connection !== "waking") wakingSince = Date.now();
  if (c === "online") wakingSince = null;
  lastError = err;
  connection = c;
  listeners.forEach((l) => l(connection, { since: wakingSince, lastError }));
}

export function onConnection(l: Listener): () => void {
  listeners.add(l);
  l(connection, { since: wakingSince, lastError });
  return () => {
    listeners.delete(l);
  };
}

const RETRYABLE = new Set([502, 503, 504]);
const WAKE_BUDGET_MS = 90_000;
const JSON_HEADERS = { "Content-Type": "application/json" };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (body?.detail) return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    /* not JSON */
  }
  return `${res.status} ${res.statusText}`;
}

/** Fetch with cold-start handling. Only idempotent requests are retried automatically. */
async function request<T>(path: string, init?: RequestInit, retry = (init?.method ?? "GET") === "GET"): Promise<T> {
  const started = Date.now();
  let attempt = 0;
  for (;;) {
    try {
      const res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
      if (RETRYABLE.has(res.status) && retry && Date.now() - started < WAKE_BUDGET_MS) {
        setConnection("waking", `${res.status} from server`);
      } else if (!res.ok) {
        if (!RETRYABLE.has(res.status)) setConnection("online");
        else setConnection("offline", `${res.status} from server`);
        throw new ApiError(await errorMessage(res), res.status);
      } else {
        setConnection("online");
        return (await res.json()) as T;
      }
    } catch (e) {
      if (e instanceof ApiError) throw e;
      // TypeError: network failure / CORS / server asleep
      if (!retry || Date.now() - started >= WAKE_BUDGET_MS) {
        setConnection("offline", (e as Error).message);
        throw new ApiError(`Cannot reach the AP Sentinel API at ${API_URL}. It may be starting up; try again in a moment.`, 0);
      }
      setConnection("waking", (e as Error).message);
    }
    attempt += 1;
    await sleep(Math.min(8000, 1000 * 2 ** Math.min(attempt, 3)));
  }
}

/** Make sure the API is awake before a non-idempotent call (upload / run / resolve). */
export async function ensureAwake(): Promise<void> {
  if (connection === "online") return;
  await request<{ status: string }>("/api/ping");
}

async function mutate<T>(path: string, init: RequestInit): Promise<T> {
  await ensureAwake();
  return request<T>(path, init, false);
}

export const api = {
  health: () => request<Health>("/api/health"),
  samples: () => request<Sample[]>("/api/samples"),
  ping: () => request<{ status: string }>("/api/ping"),
  runSample: (name: string) =>
    mutate<{ run_id: number }>(`/api/samples/${encodeURIComponent(name)}/run`, { method: "POST" }),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return mutate<{ run_id: number; run_ids?: number[]; source?: string }>("/api/invoices/upload", { method: "POST", body: fd });
  },
  runs: () => request<RunSummary[]>("/api/invoices?limit=500"),
  run: (id: number) => request<RunDetail>(`/api/invoices/${id}`),
  resolve: (id: number, body: ResolveBody) =>
    mutate<{ run: RunDetail; policy_rule: { id: number; structured_override: Record<string, unknown> } | null }>(
      `/api/invoices/${id}/resolve`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    ),
  metrics: () => request<Metrics>("/api/metrics"),
  pos: () => request<PurchaseOrder[]>("/api/pos"),
  vendors: () => request<Vendor[]>("/api/vendors"),
  policies: () => request<Policy[]>("/api/policies"),
  deletePolicy: (id: number) => mutate<{ id: number }>(`/api/policies/${id}`, { method: "DELETE" }),
  resetDemo: () => mutate<{ status: string }>("/api/reset-demo", { method: "POST" }),
  savePolicy: (id: number, body: { policy_rule: string; policy_scope: "VENDOR" | "GLOBAL"; reviewer: string }) =>
    mutate<{ policy_rule: { id: number; structured_override: Record<string, unknown> } }>(`/api/invoices/${id}/policy`, {
      method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body),
    }),
  rerun: (id: number) => mutate<{ run_id: number; run_ids: number[] }>(`/api/invoices/${id}/rerun`, { method: "POST" }),
  createVendor: (body: NewVendor) =>
    mutate<Vendor>("/api/vendors", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) }),
  createPo: (body: NewPurchaseOrder) =>
    mutate<PurchaseOrder>("/api/purchase-orders", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) }),
  sampleInvoiceUrl: (po: string) => `${API_URL}/api/purchase-orders/${encodeURIComponent(po)}/sample-invoice`,
  erpCsv: async (): Promise<Blob> => {
    await ensureAwake();
    const res = await fetch(`${API_URL}/api/exports/erp.csv`, { cache: "no-store" });
    if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
    return res.blob();
  },
  pdfUrl: (id: number) => `${API_URL}/api/invoices/${id}/pdf`,
  streamUrl: (id: number) => `${API_URL}/api/invoices/${id}/stream`,
};
