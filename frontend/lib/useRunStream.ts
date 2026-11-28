"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError, type RunStatus, type StageStatus, type Violation } from "./api";

export const STAGE_DEFS = [
  { index: 1, name: "INGEST", label: "Ingestion & triage", hint: "PDF validation, SHA-256, text vs. vision OCR" },
  { index: 2, name: "EXTRACT", label: "Multimodal extraction", hint: "Gemini structured JSON with per-field confidence" },
  { index: 3, name: "MATH_AUDIT", label: "Deterministic math", hint: "Decimal line, subtotal and total recomputation" },
  { index: 4, name: "VENDOR_DEDUP", label: "Vendor & duplicate check", hint: "Vendor master, exact and near-duplicate fraud" },
  { index: 5, name: "PO_MATCH", label: "PO match & policy", hint: "Explicit/implicit PO, split-PO balance, tolerance" },
  { index: 6, name: "DECISION", label: "Decision & action", hint: "Verdict, PO drawdown, summary and vendor email" },
];

export interface StageView {
  index: number;
  name: string;
  label: string;
  hint: string;
  status: StageStatus;
  duration_ms: number | null;
  detail: Record<string, unknown> | null;
  violations: Violation[];
}

export interface CompleteEvent {
  status: RunStatus;
  decision_summary: string | null;
  confidence_score: string | null;
  matched_po_number: string | null;
  processing_time_ms: number | null;
  total_cost_inr: string | null;
  billing_tier?: string;
  violations: Violation[];
  drafted_action_email: string | null;
}

export type StreamMode = "idle" | "sse" | "polling" | "done";

/** Live, non-fatal status from the backend, e.g. a Gemini 429 back-off in progress. */
export interface RunNotice {
  kind: string;
  message: string;
  retry_in_s?: number;
  at: number;
}

function freshStages(): Record<number, StageView> {
  const out: Record<number, StageView> = {};
  for (const d of STAGE_DEFS) out[d.index] = { ...d, status: "PENDING", duration_ms: null, detail: null, violations: [] };
  return out;
}

interface StageEventData {
  stage_index: number;
  status: StageStatus;
  duration_ms?: number | null;
  detail?: Record<string, unknown> | null;
  violations?: Violation[];
}

/** Live run state over SSE, with automatic fallback to polling if the stream drops. */
export function useRunStream(runId: number | null) {
  const [stages, setStages] = useState<Record<number, StageView>>(freshStages);
  const [complete, setComplete] = useState<CompleteEvent | null>(null);
  const [mode, setMode] = useState<StreamMode>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<RunNotice | null>(null);
  const [owner, setOwner] = useState<number | null>(null); // which run the state above belongs to
  const doneRef = useRef(false);

  useEffect(() => {
    if (runId === null) {
      setMode("idle");
      return;
    }
    doneRef.current = false;
    setOwner(runId);
    setStages(freshStages());
    setComplete(null);
    setError(null);
    setNotice(null);
    setMode("sse");

    let pollTimer: ReturnType<typeof setTimeout> | undefined;
    let cancelled = false;

    // Ignore anything that arrives after this effect was torn down or that belongs to another run.
    const isStale = (d: { run_id?: number }) => cancelled || (d.run_id !== undefined && d.run_id !== runId);

    const applyStage = (d: StageEventData) => {
      if (cancelled) return;
      // a stage that progressed means any earlier retry notice is over
      if (d.status !== "RUNNING") setNotice(null);
      setStages((prev) => {
        const cur = prev[d.stage_index];
        if (!cur) return prev;
        return {
          ...prev,
          [d.stage_index]: {
            ...cur,
            status: d.status,
            duration_ms: d.duration_ms ?? cur.duration_ms,
            detail: d.detail ?? cur.detail,
            violations: d.violations ?? cur.violations,
          },
        };
      });
    };

    const finish = (c: CompleteEvent) => {
      if (cancelled) return;
      doneRef.current = true;
      setNotice(null);
      setComplete(c);
      setMode("done");
    };

    const poll = async () => {
      if (cancelled) return;
      try {
        const run = await api.run(runId);
        if (cancelled) return;
        for (const s of run.stages) {
          if (s.stage_index > 6) continue;
          applyStage({
            stage_index: s.stage_index,
            status: s.status,
            duration_ms: s.duration_ms,
            detail: s.detail,
            violations: run.rule_violations.filter((v) => v.stage === s.stage_name),
          });
        }
        if (run.status !== "PROCESSING") {
          finish({
            status: run.status,
            decision_summary: run.decision_summary,
            confidence_score: run.confidence_score,
            matched_po_number: run.matched_po_number,
            processing_time_ms: run.processing_time_ms,
            total_cost_inr: run.total_cost_inr,
            billing_tier: run.billing_tier,
            violations: run.rule_violations,
            drafted_action_email: run.drafted_action_email,
          });
          return;
        }
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.status === 404) {
          // e.g. an old ?run= link after a demo reset: stop instead of polling forever
          setError(`Run #${runId} no longer exists. It was probably cleared by a demo reset.`);
          setMode("done");
          return;
        }
        setError((e as Error).message);
      }
      if (!cancelled) pollTimer = setTimeout(poll, 1000);
    };

    const es = new EventSource(api.streamUrl(runId));
    const parse = <T,>(e: Event): (T & { run_id?: number }) | null => {
      try {
        return JSON.parse((e as MessageEvent).data) as T & { run_id?: number };
      } catch {
        return null; // a malformed frame must never crash the page
      }
    };
    es.addEventListener("stage", (e) => {
      const d = parse<StageEventData>(e);
      if (d && !isStale(d)) applyStage(d);
    });
    es.addEventListener("notice", (e) => {
      const d = parse<{ kind: string; message: string; retry_in_s?: number }>(e);
      if (d && !isStale(d)) setNotice({ kind: d.kind, message: d.message, retry_in_s: d.retry_in_s, at: Date.now() });
    });
    es.addEventListener("complete", (e) => {
      const d = parse<CompleteEvent>(e);
      if (!d || isStale(d)) return;
      finish(d);
      es.close();
    });
    es.onerror = () => {
      es.close();
      if (doneRef.current || cancelled) return;
      setMode("polling");
      poll();
    };

    // Safety net: if the "complete" frame is ever lost (proxy hiccup, server restart), check the
    // stored run every 15 s and finish from the database instead of spinning forever.
    const watchdog = setInterval(async () => {
      if (cancelled || doneRef.current) return;
      try {
        const run = await api.run(runId);
        if (!cancelled && !doneRef.current && run.status !== "PROCESSING") {
          es.close();
          poll();
        }
      } catch {
        /* the banner reports connectivity; keep waiting */
      }
    }, 15000);

    return () => {
      clearInterval(watchdog);
      cancelled = true;
      es.close(); // always release the previous stream before a new run starts
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [runId]);

  // Between switching runs and the effect running, the state still describes the previous run: never expose it.
  const current = owner === runId;
  const shown = current ? stages : freshStages();
  const idle: StreamMode = "idle";
  return {
    stages: STAGE_DEFS.map((d) => shown[d.index]),
    complete: current ? complete : null,
    mode: current ? mode : idle,
    error: current ? error : null,
    notice: current ? notice : null,
  };
}
