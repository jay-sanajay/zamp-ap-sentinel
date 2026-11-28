"use client";

import { useSyncExternalStore } from "react";
import { api, ApiError, type RunStatus } from "./api";

/**
 * The one place a run can be started. It lives outside React so the lock (and a batch queue) survive
 * page navigation: while anything is processing, every upload zone and sample button stays disabled.
 */

export const MAX_BATCH = 5;
const POLL_MS = 1000;
const RUN_TIMEOUT_MS = 5 * 60_000;

export interface QueueItem {
  name: string;
  state: "waiting" | "running" | "done" | "failed";
  runIds: number[];
  results: RunStatus[];
  error?: string;
}

export interface RunnerState {
  /** Key of the launch being submitted (sample name, "upload", "rerun"). */
  starting: string | null;
  /** The run currently being processed. */
  activeRunId: number | null;
  /** Ask the inspector to show a run; seq changes on every new request. */
  focus: { id: number; seq: number } | null;
  queue: QueueItem[] | null;
  summary: string | null;
  error: string | null;
  busy: boolean;
}

const IDLE: RunnerState = {
  starting: null, activeRunId: null, focus: null, queue: null, summary: null, error: null, busy: false,
};

let state: RunnerState = IDLE;
let generation = 0; // bumped by resetRunner(): older async work stops touching the state
let seq = 0;
const listeners = new Set<() => void>();

function set(patch: Partial<RunnerState>) {
  const next = { ...state, ...patch };
  next.busy =
    next.starting !== null || next.activeRunId !== null ||
    !!next.queue?.some((q) => q.state === "waiting" || q.state === "running");
  state = next;
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}

export function useRunner(): RunnerState {
  return useSyncExternalStore(subscribe, () => state, () => IDLE);
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Resolve with the final status once the run leaves PROCESSING, or null if it is gone or takes too long. */
async function waitFor(id: number, gen: number): Promise<RunStatus | null> {
  const started = Date.now();
  while (gen === generation && Date.now() - started < RUN_TIMEOUT_MS) {
    try {
      const run = await api.run(id);
      if (run.status !== "PROCESSING") return run.status;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      // transient network trouble: keep waiting, the connection banner explains it
    }
    await sleep(POLL_MS);
  }
  return null;
}

type Started = { run_id: number; run_ids?: number[] };

/** Submit one job and hold the lock until every run it created has finished. */
async function submit(fn: () => Promise<Started>, gen: number, onIds: (ids: number[]) => void): Promise<RunStatus[]> {
  const res = await fn();
  if (gen !== generation) return [];
  const ids = res.run_ids?.length ? res.run_ids : [res.run_id];
  onIds(ids);
  set({ starting: null, activeRunId: ids[0], focus: { id: ids[0], seq: ++seq } });
  const results: RunStatus[] = [];
  for (const id of ids) {
    if (gen !== generation) break;
    set({ activeRunId: id });
    const status = await waitFor(id, gen);
    if (status) results.push(status);
  }
  return results;
}

export async function launch(key: string, fn: () => Promise<Started>): Promise<void> {
  if (state.busy) return; // never let two runs race
  const gen = generation;
  set({ starting: key, error: null, queue: null, summary: null });
  try {
    await submit(fn, gen, () => undefined);
  } catch (e) {
    if (gen === generation) set({ error: (e as Error).message });
  } finally {
    if (gen === generation) set({ starting: null, activeRunId: null });
  }
}

function summarise(items: QueueItem[]): string {
  const all = items.flatMap((i) => i.results);
  const count = (s: RunStatus) => all.filter((r) => r === s).length;
  const parts = [
    `${count("APPROVED")} approved`,
    `${count("NEEDS_REVIEW")} for review`,
    `${count("REJECTED")} rejected`,
  ];
  const failed = items.filter((i) => i.state === "failed").length;
  if (failed) parts.push(`${failed} could not be processed`);
  return `Batch complete: ${items.length} files · ${parts.join(" · ")}`;
}

/** Upload several files one after another, so they never compete for the database or the model quota. */
export async function launchBatch(files: File[]): Promise<void> {
  if (state.busy || files.length === 0) return;
  const gen = generation;
  const items: QueueItem[] = files.map((f) => ({ name: f.name, state: "waiting", runIds: [], results: [] }));
  const update = (i: number, patch: Partial<QueueItem>) => {
    items[i] = { ...items[i], ...patch };
    if (gen === generation) set({ queue: [...items] });
  };
  set({ queue: [...items], error: null, summary: null });
  for (let i = 0; i < files.length && gen === generation; i++) {
    update(i, { state: "running" });
    try {
      const results = await submit(() => api.upload(files[i]), gen, (runIds) => update(i, { runIds }));
      update(i, results.length ? { state: "done", results } : { state: "failed", error: "No result received" });
    } catch (e) {
      update(i, { state: "failed", error: (e as Error).message });
    }
    if (gen === generation) set({ starting: null, activeRunId: null });
  }
  if (gen === generation) set({ summary: summarise(items) });
}

/** Take the lock for a run that is already processing (page reload, or opened from the ledger). */
export async function adopt(id: number): Promise<void> {
  if (state.busy) return;
  const gen = generation;
  set({ activeRunId: id });
  await waitFor(id, gen);
  if (gen === generation) set({ activeRunId: null });
}

export function dismissBatch(): void {
  if (!state.busy) set({ queue: null, summary: null });
}

export function dismissSummary(): void {
  set({ summary: null });
}

export function resetRunner(): void {
  generation += 1;
  set({ ...IDLE });
}
