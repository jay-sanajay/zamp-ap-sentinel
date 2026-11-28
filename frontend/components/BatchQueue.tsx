"use client";

import { CheckCircle2, Clock, Layers, Loader2, X, XCircle } from "lucide-react";
import { useEffect } from "react";
import { cls } from "@/lib/format";
import { dismissBatch, dismissSummary, useRunner } from "@/lib/runner";
import { StatusPill } from "./ui";

/** Inline progress for a multi-file drop, plus a summary toast when it finishes. */
export default function BatchQueue({ onSelect }: { onSelect: (runId: number) => void }) {
  const { queue, summary, busy } = useRunner();

  useEffect(() => {
    if (!summary) return;
    const t = setTimeout(dismissSummary, 8000);
    return () => clearTimeout(t);
  }, [summary]);

  if (!queue) return null;
  const finished = queue.filter((q) => q.state === "done" || q.state === "failed").length;
  const current = Math.min(finished + 1, queue.length);

  return (
    <div className="mt-4 rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center gap-2 px-4 py-2.5 text-sm font-semibold text-slate-800">
        <Layers className="h-4 w-4 text-blue-600" />
        {finished < queue.length ? `Processing ${current} of ${queue.length}…` : `Batch of ${queue.length} finished`}
        <div className="ml-3 h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-full rounded-full bg-blue-500 transition-all duration-500"
            style={{ width: `${Math.round((finished / queue.length) * 100)}%` }}
          />
        </div>
        {!busy && (
          <button onClick={dismissBatch} aria-label="Dismiss batch" className="rounded p-1 text-slate-400 hover:bg-slate-100">
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
      <ul className="divide-y divide-slate-100 border-t border-slate-100 text-sm">
        {queue.map((q, i) => (
          <li key={`${i}-${q.name}`} className="flex flex-wrap items-center gap-2 px-4 py-2">
            {q.state === "running" ? (
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
            ) : q.state === "done" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            ) : q.state === "failed" ? (
              <XCircle className="h-4 w-4 text-rose-600" />
            ) : (
              <Clock className="h-4 w-4 text-slate-300" />
            )}
            <span className={cls("min-w-0 max-w-[22rem] truncate", q.state === "waiting" ? "text-slate-400" : "text-slate-700")}>
              {q.name}
            </span>
            {q.error && <span className="text-xs text-rose-600">{q.error}</span>}
            <span className="ml-auto flex items-center gap-2">
              {q.results.map((s, j) => (
                <StatusPill key={j} status={s} />
              ))}
              {q.runIds.map((id) => (
                <button key={id} onClick={() => onSelect(id)} className="num text-xs text-slate-500 underline-offset-2 hover:underline">
                  view #{id}
                </button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      {summary && (
        <div
          role="status"
          className="fixed bottom-6 right-6 z-50 flex max-w-md items-start gap-2 rounded-lg bg-slate-900 px-4 py-3 text-sm text-white shadow-lg"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
          <span>{summary}</span>
          <button onClick={dismissSummary} aria-label="Close" className="ml-2 text-slate-400 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  );
}
