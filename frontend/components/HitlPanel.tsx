"use client";

import { Brain, Check, Copy, Loader2, Mail, RotateCw, Save, ShieldAlert, ThumbsDown, ThumbsUp, UserCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type RunDetail } from "@/lib/api";
import { cls, when } from "@/lib/format";
import { launch, useRunner } from "@/lib/runner";
import { Button, Card, CardHeader, ErrorNote } from "./ui";

export default function HitlPanel({
  run,
  onResolved,
  onSelect,
}: {
  run: RunDetail;
  onResolved: (r: RunDetail) => void;
  onSelect: (runId: number) => void;
}) {
  const runner = useRunner();
  const [saving, setSaving] = useState(false);
  const [taught, setTaught] = useState<Record<string, unknown> | null>(null);
  const [email, setEmail] = useState(run.drafted_action_email ?? "");
  const [copied, setCopied] = useState(false);
  const [rule, setRule] = useState("");
  const [scope, setScope] = useState<"VENDOR" | "GLOBAL">("VENDOR");
  const [reviewer, setReviewer] = useState("ap.manager");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"APPROVE" | "REJECT" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    setEmail(run.drafted_action_email ?? "");
    setSaved(null);
    setError(null);
  }, [run.id, run.drafted_action_email]);

  const resolved = run.auto_decided === false;
  const overridingRejection = run.status === "REJECTED";

  async function copy() {
    let ok = false;
    try {
      await navigator.clipboard.writeText(email);
      ok = true;
    } catch {
      // Clipboard API is blocked on plain-http origins and some browsers: fall back to a hidden textarea.
      const ta = document.createElement("textarea");
      ta.value = email;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      }
      ta.remove();
    }
    setCopied(ok);
    if (!ok) setError("Could not access the clipboard; select the email text and copy it manually.");
    setTimeout(() => setCopied(false), 1800);
  }

  async function saveRule() {
    setSaving(true);
    setError(null);
    try {
      const res = await api.savePolicy(run.id, {
        policy_rule: rule.trim(), policy_scope: scope, reviewer: reviewer.trim() || "ap.manager",
      });
      setTaught(res.policy_rule.structured_override);
      setRule(""); // already saved: approving afterwards must not store it twice
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function resolve(action: "APPROVE" | "REJECT") {
    setBusy(action);
    setError(null);
    try {
      const res = await api.resolve(run.id, {
        action,
        reviewer: reviewer.trim() || "ap.manager",
        note: note.trim() || undefined,
        policy_rule: rule.trim() || undefined,
        policy_scope: scope,
      });
      setSaved(res.policy_rule?.structured_override ?? null);
      setRule("");
      onResolved(res.run);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (run.superseded_by !== null) {
    const next = run.superseded_by;
    return (
      <Card>
        <CardHeader title="Human review" icon={<UserCheck className="h-4 w-4 text-slate-500" />} />
        <div className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm text-slate-700">
          This run was replaced by a re-run.
          <Button onClick={() => onSelect(next)}>Open run #{next}</Button>
        </div>
      </Card>
    );
  }

  if (resolved) {
    return (
      <Card>
        <CardHeader title="Human review" icon={<UserCheck className="h-4 w-4 text-slate-500" />} />
        <div className="space-y-2 px-4 py-3 text-sm text-slate-700">
          <div>
            Marked <span className="font-medium">{run.status.replace("_", " ")}</span> by{" "}
            <span className="num">{run.resolved_by}</span> on {when(run.resolved_at)}.
          </div>
          {run.resolution_note && <div className="text-slate-500">“{run.resolution_note}”</div>}
          {saved && (
            <div className="rounded-lg border border-violet-200 bg-violet-50 p-3">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-violet-800">
                <Brain className="h-3.5 w-3.5" /> Policy learned, applied to future runs
              </div>
              <pre className="num overflow-auto text-[11px] text-violet-900">{JSON.stringify(saved, null, 2)}</pre>
            </div>
          )}
        </div>
      </Card>
    );
  }

  return (
    <Card className="ring-1 ring-amber-200">
      <CardHeader
        title="Human-in-the-loop review"
        icon={<ShieldAlert className="h-4 w-4 text-amber-500" />}
        right={<span className="text-xs text-slate-500">Decision is yours</span>}
      />
      <div className="space-y-4 p-4">
        {email && (
          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <label className="flex items-center gap-1.5 text-xs font-medium text-slate-600">
                <Mail className="h-3.5 w-3.5" /> Drafted vendor email
              </label>
              <button
                onClick={copy}
                className={cls(
                  "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium ring-1 ring-inset transition",
                  copied
                    ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                    : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50",
                )}
              >
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copied!" : "Copy Email"}
              </button>
            </div>
            <textarea
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              rows={8}
              className="num w-full rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-relaxed text-slate-800 focus:border-slate-400 focus:outline-none"
            />
          </div>
        )}

        <div>
          <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-slate-600">
            <Brain className="h-3.5 w-3.5" /> Teach a policy rule (optional, plain English)
          </label>
          <textarea
            value={rule}
            onChange={(e) => setRule(e.target.value)}
            rows={2}
            placeholder='e.g. "For this vendor, accept freight up to ₹6,000 without review."'
            className="w-full rounded-lg border border-slate-200 p-2.5 text-sm focus:border-slate-400 focus:outline-none"
          />
          <div className="mt-1.5 flex items-center gap-3 text-xs text-slate-600">
            <span>Applies to</span>
            {(["VENDOR", "GLOBAL"] as const).map((v) => (
              <label key={v} className="inline-flex cursor-pointer items-center gap-1">
                <input type="radio" checked={scope === v} onChange={() => setScope(v)} className="accent-slate-900" />
                {v === "VENDOR" ? "this vendor" : "all vendors"}
              </label>
            ))}
            {!overridingRejection && (
              <Button className="ml-auto" disabled={saving || busy !== null || rule.trim().length < 3} onClick={saveRule}>
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save rule
              </Button>
            )}
          </div>
          {taught && (
            <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50 p-3">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-violet-800">
                <Check className="h-3.5 w-3.5" /> Policy saved. The engine will apply:
              </div>
              <pre className="num overflow-auto text-[11px] text-violet-900">{JSON.stringify(taught, null, 2)}</pre>
              <Button
                variant="primary"
                className="mt-3 w-full py-2.5"
                disabled={runner.busy || busy !== null}
                onClick={() => void launch("rerun", () => api.rerun(run.id))}
              >
                {runner.busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCw className="h-4 w-4" />}
                Re-run Invoice with New Policy
              </Button>
              {runner.error && <div className="mt-2 text-xs text-rose-700">{runner.error}</div>}
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-2">
          <input
            value={reviewer}
            onChange={(e) => setReviewer(e.target.value)}
            placeholder="Reviewer"
            className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-sm focus:border-slate-400 focus:outline-none"
          />
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Note for the audit trail"
            className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-sm focus:border-slate-400 focus:outline-none"
          />
        </div>

        {overridingRejection && (
          <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">
            This invoice was rejected automatically. Approving overrides a hard control and is recorded in the audit trail.
          </div>
        )}
        <ErrorNote message={error} />

        <div className="flex gap-2">
          <Button variant="success" className="flex-1" disabled={busy !== null} onClick={() => resolve("APPROVE")}>
            {busy === "APPROVE" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ThumbsUp className="h-4 w-4" />}
            {overridingRejection ? "Override & approve" : "Approve"}
          </Button>
          <Button variant="danger" className={cls("flex-1")} disabled={busy !== null} onClick={() => resolve("REJECT")}>
            {busy === "REJECT" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ThumbsDown className="h-4 w-4" />}
            {overridingRejection ? "Confirm rejection" : "Reject"}
          </Button>
        </div>
      </div>
      {copied && (
        <div
          role="status"
          className="fixed bottom-6 right-6 z-50 inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm text-white shadow-lg"
        >
          <Check className="h-4 w-4 text-emerald-400" /> Copied! Email is on your clipboard.
        </div>
      )}
    </Card>
  );
}
