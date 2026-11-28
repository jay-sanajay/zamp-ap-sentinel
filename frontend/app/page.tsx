"use client";

import { ArrowLeft, Hourglass, RotateCw, ScanLine } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import DecisionCard from "@/components/DecisionCard";
import DocumentPane from "@/components/DocumentPane";
import HitlPanel from "@/components/HitlPanel";
import RecentRuns from "@/components/RecentRuns";
import BatchQueue from "@/components/BatchQueue";
import LineItemDiff from "@/components/LineItemDiff";
import RunLauncher from "@/components/RunLauncher";
import { RESET_EVENT } from "@/components/Sidebar";
import StageStepper from "@/components/StageStepper";
import { Button, Card, ErrorNote, PageHeader } from "@/components/ui";
import { api, type RunDetail } from "@/lib/api";
import { adopt, launch, useRunner } from "@/lib/runner";
import { useRunStream } from "@/lib/useRunStream";

function toRunId(raw: string | null): number | null {
  const n = Number(raw);
  return raw && Number.isInteger(n) && n > 0 ? n : null;
}

function RunInvoice() {
  const params = useSearchParams();
  const router = useRouter();
  const initial = toRunId(params.get("run"));
  const [runId, setRunId] = useState<number | null>(initial);
  const runner = useRunner();
  const wantedRef = useRef<number | null>(initial);
  const seenFocus = useRef(runner.focus?.seq ?? 0);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [previousId, setPreviousId] = useState<number | null>(null);
  const { stages, complete, mode, error, notice } = useRunStream(runId);

  // Follow ?run= when navigating from the dashboard's "Inspect Run".
  useEffect(() => {
    setRunId(toRunId(params.get("run")));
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
      const record = await api.run(id);
      if (wantedRef.current !== id) return; // a slow reply for a run no longer on screen
      setRun(record);
      setLoadError(null);
      if (record.status === "PROCESSING") void adopt(id);
    } catch (e) {
      if (wantedRef.current === id) setLoadError((e as Error).message);
    }
  }, []);

  // Fetch the full record once the run starts, and again when the decision lands.
  useEffect(() => {
    wantedRef.current = runId;
    setRun(null);
    setLoadError(null);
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

  // A newly launched run (sample, upload, batch item or re-run) takes over the inspector.
  useEffect(() => {
    const f = runner.focus;
    if (f && f.seq !== seenFocus.current) {
      seenFocus.current = f.seq;
      show(f.id);
    }
  });

  const current = run && run.id === runId ? run : null;
  // The stream gave up and there is no record: nothing to inspect (e.g. an old link after a reset).
  const missing = mode === "done" && !complete && !current;
  const finished = current && current.status !== "PROCESSING" ? current : null;
  const needsHuman = !!finished &&
    (finished.status === "NEEDS_REVIEW" || finished.status === "REJECTED" || finished.auto_decided === false);
  const showHitl = needsHuman && !(finished?.status === "REJECTED" && finished.auto_decided === null);
  const retryable = finished?.status === "NEEDS_REVIEW" && finished.superseded_by === null &&
    finished.rule_violations.some((v) => v.code === "SYSTEM_ERROR" || v.code === "EXTRACTION_FAILED");

  return (
    <>
      <PageHeader
        title="Run Invoice"
        subtitle="Upload a vendor invoice or pick a demo sample. Every stage streams live and every number is recomputed in Decimal."
      />
      <RunLauncher />
      <BatchQueue onSelect={show} />
      <RecentRuns
        activeId={runId}
        refreshKey={`${runId}-${complete ? "done" : "live"}-${current?.status ?? ""}-${runner.activeRunId ?? "idle"}`}
        onSelect={show}
      />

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
          <ErrorNote message={error ?? loadError} />
          {retryable && finished && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
              <Hourglass className="h-4 w-4 shrink-0" />
              <span>The AI service or a processing step did not finish. Nothing was approved or paid.</span>
              <Button className="ml-auto" disabled={runner.busy} onClick={() => void launch("rerun", () => api.rerun(finished.id))}>
                <RotateCw className="h-4 w-4" /> Retry this invoice
              </Button>
            </div>
          )}
          {notice && !complete && (
            <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
              <Hourglass className="h-4 w-4 shrink-0 animate-pulse" />
              <div>
                <span className="font-medium">Waiting on Gemini.</span> {notice.message}. The run continues
                automatically; if retries run out it goes to human review, never to a wrong approval.
              </div>
            </div>
          )}
          {!missing && (
            <>
              <DecisionCard complete={complete} run={finished} />
              {finished?.reconciliation && <LineItemDiff rec={finished.reconciliation} />}
              <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
                <DocumentPane runId={runId} extracted={current?.extracted_data ?? null} hasPdf={current ? (current.has_pdf ?? true) : undefined} />
                <div className="space-y-4">
                  <StageStepper stages={stages} mode={mode} />
                  {showHitl && finished && <HitlPanel key={finished.id} run={finished} onResolved={setRun} onSelect={show} />}
                </div>
              </div>
            </>
          )}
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
