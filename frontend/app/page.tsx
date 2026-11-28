"use client";

import { ArrowLeft, Hourglass, ScanLine } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import DecisionCard from "@/components/DecisionCard";
import DocumentPane from "@/components/DocumentPane";
import HitlPanel from "@/components/HitlPanel";
import RecentRuns from "@/components/RecentRuns";
import RunLauncher from "@/components/RunLauncher";
import { RESET_EVENT } from "@/components/Sidebar";
import StageStepper from "@/components/StageStepper";
import { Card, ErrorNote, PageHeader } from "@/components/ui";
import { api, type RunDetail } from "@/lib/api";
import { useRunStream } from "@/lib/useRunStream";

function RunInvoice() {
  const params = useSearchParams();
  const router = useRouter();
  const initial = params.get("run");
  const [runId, setRunId] = useState<number | null>(initial ? Number(initial) : null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [previousId, setPreviousId] = useState<number | null>(null);
  const { stages, complete, mode, error, notice } = useRunStream(runId);

  // Follow ?run= when navigating from the dashboard's "Inspect Run".
  useEffect(() => {
    const p = params.get("run");
    setRunId(p ? Number(p) : null);
  }, [params]);

  useEffect(() => {
    const onReset = () => {
      setRunId(null);
      setRun(null);
      setPreviousId(null);
    };
    window.addEventListener(RESET_EVENT, onReset);
    return () => window.removeEventListener(RESET_EVENT, onReset);
  }, []);

  const loadRun = useCallback(async (id: number) => {
    try {
      setRun(await api.run(id));
      setLoadError(null);
    } catch (e) {
      setLoadError((e as Error).message);
    }
  }, []);

  // Fetch the full record once the run starts, and again when the decision lands.
  useEffect(() => {
    setRun(null);
    if (runId !== null) loadRun(runId);
  }, [runId, loadRun]);

  useEffect(() => {
    if (complete && runId !== null) loadRun(runId);
  }, [complete, runId, loadRun]);

  // Switch the inspector to another run. The run being replaced is never lost: it stays in
  // "Recent runs" and a one-click "back" link is shown for the new run.
  function show(id: number) {
    if (id === runId) return;
    setPreviousId(runId);
    router.replace(`/?run=${id}`);
    setRunId(id);
  }

  const finished = run && run.status !== "PROCESSING";
  const needsHuman = finished && (run.status === "NEEDS_REVIEW" || run.status === "REJECTED" || run.auto_decided === false);
  const showHitl = needsHuman && !(run.status === "REJECTED" && run.auto_decided === null);

  return (
    <>
      <PageHeader
        title="Run Invoice"
        subtitle="Upload a vendor invoice or pick a demo sample. Every stage streams live and every number is recomputed in Decimal."
      />
      <RunLauncher onStarted={show} busy={runId !== null && !complete && mode !== "idle"} />
      <RecentRuns activeId={runId} refreshKey={`${runId}-${complete ? "done" : "live"}-${run?.status ?? ""}`} onSelect={show} />

      {runId === null ? (
        <Card className="mt-6 flex flex-col items-center justify-center px-6 py-20 text-center">
          <ScanLine className="h-8 w-8 text-slate-300" />
          <div className="mt-3 text-sm font-medium text-slate-700">No invoice in the inspector yet</div>
          <div className="mt-1 max-w-md text-sm text-slate-500">
            Start with <span className="font-medium">Happy Path</span>, then try{" "}
            <span className="font-medium">Near-Duplicate Fraud</span> and teach a policy on{" "}
            <span className="font-medium">Freight Variance</span>.
          </div>
        </Card>
      ) : (
        <div className="mt-6 space-y-4">
          {previousId !== null && previousId !== runId && (
            <button
              onClick={() => show(previousId)}
              className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-900"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Back to previous result (run #{previousId})
            </button>
          )}
          <ErrorNote message={loadError ?? error} />
          {notice && !complete && (
            <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
              <Hourglass className="h-4 w-4 shrink-0 animate-pulse" />
              <div>
                <span className="font-medium">Waiting on Gemini.</span> {notice.message}. The run continues
                automatically; if retries run out it goes to human review, never to a wrong approval.
              </div>
            </div>
          )}
          <DecisionCard complete={complete} run={finished ? run : null} />
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
            <DocumentPane runId={runId} extracted={run?.extracted_data ?? null} hasPdf={run?.id === runId ? (run.has_pdf ?? true) : undefined} />
            <div className="space-y-4">
              <StageStepper stages={stages} mode={mode} />
              {showHitl && run && <HitlPanel run={run} onResolved={setRun} />}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return (
    <Suspense fallback={null}>
      <RunInvoice />
    </Suspense>
  );
}
