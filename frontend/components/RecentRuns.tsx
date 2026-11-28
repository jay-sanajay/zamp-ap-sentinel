"use client";

import { History } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type RunSummary } from "@/lib/api";
import { cls } from "@/lib/format";

const DOT: Record<string, string> = {
  APPROVED: "bg-emerald-500",
  NEEDS_REVIEW: "bg-amber-500",
  REJECTED: "bg-rose-500",
  PROCESSING: "bg-blue-500 animate-pulse",
};

function label(r: RunSummary): string {
  const name = r.filename.replace(/\.pdf$/i, "").replace(/^\d+_/, "").replace(/_/g, " ");
  return name.length > 28 ? `${name.slice(0, 27)}…` : name;
}

/**
 * Every run stays one click away: starting a new sample never discards the previous result,
 * it just becomes another tab here (backed by the server's run ledger, so it survives refreshes).
 */
export default function RecentRuns({
  activeId,
  refreshKey,
  onSelect,
}: {
  activeId: number | null;
  refreshKey: string;
  onSelect: (id: number) => void;
}) {
  const [runs, setRuns] = useState<RunSummary[]>([]);

  useEffect(() => {
    let alive = true;
    api
      .runs()
      .then((all) => alive && setRuns(all.slice(0, 8)))
      .catch(() => undefined); // the ledger page surfaces backend errors; this strip is best-effort
    return () => {
      alive = false;
    };
  }, [refreshKey]);

  if (runs.length === 0) return null;

  return (
    <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
      <span className="inline-flex items-center gap-1 text-slate-500">
        <History className="h-3.5 w-3.5" /> Recent runs
      </span>
      {runs.map((r) => (
        <button
          key={r.id}
          onClick={() => onSelect(r.id)}
          title={`Run #${r.id} · ${r.filename} · ${r.status}`}
          className={cls(
            "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 ring-1 ring-inset transition",
            r.id === activeId
              ? "bg-slate-900 text-white ring-slate-900"
              : "bg-white text-slate-700 ring-slate-200 hover:bg-slate-50",
          )}
        >
          <span className={cls("h-1.5 w-1.5 rounded-full", DOT[r.status] ?? "bg-slate-400")} />
          <span className="num">#{r.id}</span>
          <span>{label(r)}</span>
        </button>
      ))}
    </div>
  );
}
