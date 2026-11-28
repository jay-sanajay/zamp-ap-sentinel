import { ArrowDown, Bot, Calculator, CheckCircle2, CircleAlert, Mail, ShieldX, UserCheck } from "lucide-react";
import Link from "next/link";
import { Card, CardHeader, PageHeader } from "@/components/ui";

type Stage = {
  n: number;
  name: string;
  who: "AI" | "Code" | "AI + Code";
  does: string;
  checks: string[];
};

const STAGES: Stage[] = [
  {
    n: 1,
    name: "Ingestion & triage",
    who: "Code",
    does: "Accepts a PDF or a forwarded email (.eml), validates it and fingerprints it. Text-native pages are read directly; image-only scans are rendered at 200 DPI for vision OCR.",
    checks: ["Corrupt, empty, encrypted or >10 MB files rejected", "SHA-256 file hash for exact-duplicate detection"],
  },
  {
    n: 2,
    name: "Multimodal extraction",
    who: "AI",
    does: "Gemini transcribes header fields, line items, subtotal, tax, freight and total into a strict JSON schema with a confidence score per field. It is told never to calculate or invent numbers.",
    checks: ["Missing values come back as null, never guessed", "Mandatory field below 70% confidence goes to review"],
  },
  {
    n: 3,
    name: "Deterministic math",
    who: "Code",
    does: "Recomputes every line, the subtotal and the total in exact Decimal. Handles tax added on top and tax embedded in prices (GST included).",
    checks: ["Missing invoice number, date or total named explicitly", "Any non-zero delta is reported to the cent", "Implausible tax rate (>40%) flagged"],
  },
  {
    n: 4,
    name: "Vendor & duplicate check",
    who: "Code",
    does: "Resolves the vendor against the approved vendor master (tax ID first, then fuzzy name) and looks for duplicates.",
    checks: ["Unknown or suspended vendor: hard stop", "Exact duplicate (hash or vendor + invoice #): hard stop", "Near duplicate (same total, ±14 days, >85% same lines): review", "Changed remit-to bank account: review"],
  },
  {
    n: 5,
    name: "PO match & policy",
    who: "AI + Code",
    does: "Uses the printed PO, or asks Gemini to pick from the vendor's open POs (the choice is verified against that list). Then checks split-PO balance, price and freight variance, and applies learned policy rules.",
    checks: ["Cumulative billing ≤ PO total + min(2%, ₹8,000)", "Billing more units than the PO ordered goes to review", "Bundled lines accepted only if they equal the PO value", "Only the net-of-tax amount consumes the PO", "Closed PO: hard stop; expired PO: review"],
  },
  {
    n: 6,
    name: "Decision & action",
    who: "AI + Code",
    does: "Code decides from the findings; the PO is drawn down atomically on approval. Gemini then writes a three-sentence explanation for the AP manager and, if not approved, a ready-to-send vendor email.",
    checks: ["Any hard stop → REJECTED", "Any review finding → NEEDS_REVIEW", "Otherwise → APPROVED (ready to pay)"],
  },
];

const EDGE_CASES: [string, string, string][] = [
  ["Happy Path", "APPROVED", "Clean 3-way match; PO drawn down to CLOSED atomically"],
  ["Near-Duplicate Fraud", "REVIEW / REJECTED", "Re-bill of a paid invoice under a transposed number (INV-8814 vs INV-8841)"],
  ["Split-PO (2nd half)", "APPROVED", "Second partial invoice fits the PO exactly; a cent more would not"],
  ["Implicit PO", "APPROVED", "No PO number printed; AI picks the right PO over a decoy, code verifies it"],
  ["Corrupt Math", "NEEDS_REVIEW", "Total overstated by exactly ₹4,000.00; vendor email cites the figures"],
  ["Freight Variance → teach rule", "REVIEW → APPROVED", "Reviewer teaches “accept freight up to ₹6,000”; the next invoice auto-approves"],
  ["Scanned (Vision OCR)", "APPROVED (live)", "Image-only, slightly rotated scan routed to Gemini vision"],
  ["Bundled + GST", "APPROVED", "One summary line for an itemised PO, 18% GST on top; PO drawn net of GST"],
  ["GST-Inclusive", "APPROVED", "Tax embedded in prices; totals reconcile without double-counting tax"],
  ["Email: No Invoice # / Date", "NEEDS_REVIEW", "Arrives as an email; missing fields named and a reissue request drafted"],
  ["Closed PO · Suspended Vendor", "REJECTED", "Hard stops that no learned rule can waive"],
];

const ASSUMPTIONS: [string, string][] = [
  ["System of record", "The seeded vendor master and PO table stand in for the ERP / procurement spreadsheet."],
  ["Tolerance", "Default is the smaller of 2% and ₹8,000 of the PO-priced amount; vendors can carry their own."],
  ["Tax", "POs are issued net of GST, so only the net amount consumes a PO."],
  ["Freight", "Not on POs, so it counts as variance unless a learned policy allows it."],
  ["PO required", "Auto-approval needs a matched PO, printed or inferred; otherwise a person reviews it."],
  ["Approved means", "Ready to pay and PO drawn down. Payment execution and ERP posting are out of scope."],
  ["Human control", "Reviewers resolve exceptions or override an automatic rejection once; every action is audited."],
  ["AI role", "AI reads and explains. Deterministic code decides and moves money."],
];

const WHO_STYLE: Record<Stage["who"], string> = {
  AI: "bg-violet-50 text-violet-700 ring-violet-200",
  Code: "bg-slate-100 text-slate-700 ring-slate-200",
  "AI + Code": "bg-indigo-50 text-indigo-700 ring-indigo-200",
};

export default function ProcessMap() {
  return (
    <>
      <PageHeader
        title="Process Map"
        subtitle="How an invoice goes from inbox to decision, what each stage checks, and the assumptions behind the rules."
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader title="Invoice → decision, in six stages" icon={<Calculator className="h-4 w-4" />} />
          <div className="space-y-1 p-4">
            <div className="flex items-center gap-2 rounded-lg border border-dashed border-slate-300 px-3 py-2 text-sm text-slate-600">
              <Mail className="h-4 w-4 text-slate-400" /> Input: vendor invoice PDF, or the email it arrived in
            </div>
            {STAGES.map((st) => (
              <div key={st.n}>
                <div className="flex justify-center py-1 text-slate-300">
                  <ArrowDown className="h-4 w-4" />
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="num flex h-5 w-5 items-center justify-center rounded-full bg-slate-900 text-[11px] text-white">
                      {st.n}
                    </span>
                    <span className="text-sm font-semibold text-slate-900">{st.name}</span>
                    <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ring-inset ${WHO_STYLE[st.who]}`}>
                      {st.who !== "Code" && <Bot className="h-3 w-3" />}
                      {st.who}
                    </span>
                  </div>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{st.does}</p>
                  <ul className="mt-2 flex flex-wrap gap-1.5">
                    {st.checks.map((c) => (
                      <li key={c} className="rounded bg-slate-50 px-2 py-0.5 text-xs text-slate-600 ring-1 ring-inset ring-slate-200">
                        {c}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            ))}
            <div className="flex justify-center py-1 text-slate-300">
              <ArrowDown className="h-4 w-4" />
            </div>
            <div className="grid gap-2 sm:grid-cols-3">
              <Outcome icon={<CheckCircle2 className="h-4 w-4" />} tone="emerald" title="APPROVED" text="Ready to pay; PO balance updated" />
              <Outcome icon={<CircleAlert className="h-4 w-4" />} tone="amber" title="NEEDS REVIEW" text="Person decides; can teach a rule" />
              <Outcome icon={<ShieldX className="h-4 w-4" />} tone="rose" title="REJECTED" text="Hard stop; vendor email drafted" />
            </div>
            <div className="mt-2 flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
              <UserCheck className="h-4 w-4 shrink-0 text-slate-400" />
              Reviewer decisions and plain-English rules feed back into stage 5 for the next invoice from that vendor.
            </div>
          </div>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Edge cases built and rehearsed" />
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {EDGE_CASES.map(([name, outcome, why]) => (
                  <tr key={name} className="align-top">
                    <td className="px-4 py-2">
                      <div className="font-medium text-slate-800">{name}</div>
                      <div className="text-xs text-slate-500">{why}</div>
                    </td>
                    <td className="num whitespace-nowrap px-4 py-2 text-right text-xs text-slate-600">{outcome}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
              Every one is a one-click sample on{" "}
              <Link href="/" className="font-medium text-slate-700 underline-offset-2 hover:underline">
                Run Invoice
              </Link>
              , running through the same pipeline as an upload.
            </div>
          </Card>

          <Card>
            <CardHeader title="Assumptions" />
            <dl className="divide-y divide-slate-100 text-sm">
              {ASSUMPTIONS.map(([k, v]) => (
                <div key={k} className="grid grid-cols-[120px_1fr] gap-3 px-4 py-2">
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{k}</dt>
                  <dd className="text-slate-700">{v}</dd>
                </div>
              ))}
            </dl>
          </Card>
        </div>
      </div>
    </>
  );
}

function Outcome({ icon, tone, title, text }: { icon: React.ReactNode; tone: "emerald" | "amber" | "rose"; title: string; text: string }) {
  const style = {
    emerald: "border-emerald-200 bg-emerald-50 text-emerald-800",
    amber: "border-amber-200 bg-amber-50 text-amber-800",
    rose: "border-rose-200 bg-rose-50 text-rose-800",
  }[tone];
  return (
    <div className={`rounded-lg border px-3 py-2 ${style}`}>
      <div className="flex items-center gap-1.5 text-xs font-semibold">
        {icon} {title}
      </div>
      <div className="mt-0.5 text-xs opacity-80">{text}</div>
    </div>
  );
}
