"use client";

import { FileUp, Loader2, Sparkles, UploadCloud } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Sample } from "@/lib/api";
import { cls } from "@/lib/format";
import { launch, launchBatch, MAX_BATCH, useRunner } from "@/lib/runner";
import { RESET_EVENT } from "./Sidebar";
import { ErrorNote } from "./ui";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

const TAG_STYLE: Record<string, string> = {
  happy: "ring-emerald-300 bg-emerald-50/60 text-emerald-800 hover:bg-emerald-50",
  scanned: "ring-sky-300 bg-sky-50/60 text-sky-800 hover:bg-sky-50",
  split: "ring-violet-300 bg-violet-50/60 text-violet-800 hover:bg-violet-50",
  implicit: "ring-indigo-300 bg-indigo-50/60 text-indigo-800 hover:bg-indigo-50",
  freight: "ring-amber-300 bg-amber-50/60 text-amber-800 hover:bg-amber-50",
  freight2: "ring-teal-300 bg-teal-50/60 text-teal-800 hover:bg-teal-50",
  tax: "ring-lime-300 bg-lime-50/60 text-lime-800 hover:bg-lime-50",
  vat: "ring-cyan-300 bg-cyan-50/60 text-cyan-800 hover:bg-cyan-50",
  email: "ring-fuchsia-300 bg-fuchsia-50/60 text-fuchsia-800 hover:bg-fuchsia-50",
  fraud: "ring-rose-300 bg-rose-50/60 text-rose-800 hover:bg-rose-50",
  math: "ring-orange-300 bg-orange-50/60 text-orange-800 hover:bg-orange-50",
};

export default function RunLauncher() {
  const { busy, starting, error: runError, queue } = useRunner();
  const [samples, setSamples] = useState<Sample[]>([]);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const loadSamples = useCallback(() => {
    api.samples().then(setSamples).catch((e: Error) => setError(`Could not load samples: ${e.message}`));
  }, []);

  useEffect(() => {
    loadSamples();
    window.addEventListener(RESET_EVENT, loadSamples);
    return () => window.removeEventListener(RESET_EVENT, loadSamples);
  }, [loadSamples]);

  // A file dropped beside the zone must not make the browser leave the app to open it.
  useEffect(() => {
    const block = (e: DragEvent) => e.preventDefault();
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => {
      window.removeEventListener("dragover", block);
      window.removeEventListener("drop", block);
    };
  }, []);

  function start(key: string, fn: () => Promise<{ run_id: number; run_ids?: number[] }>) {
    setError(null);
    void launch(key, fn);
  }

  function problemWith(file: File): string | null {
    const lower = file.name.toLowerCase();
    const isEmail = lower.endsWith(".eml") || file.type === "message/rfc822";
    if (!isEmail && !lower.endsWith(".pdf") && file.type !== "application/pdf")
      return `${file.name}: only PDF invoices or forwarded emails (.eml) are accepted.`;
    if (file.size === 0) return `${file.name} is empty. Please choose a valid PDF.`;
    if (file.size > MAX_UPLOAD_BYTES) return `${file.name} is ${(file.size / 1024 / 1024).toFixed(1)} MB; the limit is 10 MB.`;
    return null;
  }

  function handleFiles(list: FileList | null) {
    const files = Array.from(list ?? []);
    if (busy || files.length === 0) return;
    if (files.length > MAX_BATCH) {
      setError(`Drop up to ${MAX_BATCH} files at a time (you chose ${files.length}).`);
      return;
    }
    const problem = files.map(problemWith).find(Boolean);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    if (files.length === 1) start("upload", () => api.upload(files[0]));
    else void launchBatch(files);
  }

  const highlighted = samples.filter((s) => s.highlight);
  const others = samples.filter((s) => !s.highlight);
  const disabled = busy;
  const batching = busy && queue !== null;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,340px)_1fr]">
      <section className="flex flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
          <UploadCloud className="h-4 w-4 text-blue-600" /> Manual PDF Upload
          <span className="font-normal text-slate-500">· single or batch</span>
        </div>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            if (!disabled) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (!disabled) handleFiles(e.dataTransfer.files);
          }}
          onClick={() => !disabled && inputRef.current?.click()}
          aria-disabled={disabled}
          className={cls(
            "flex flex-1 flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-6 text-center transition",
            dragging ? "border-blue-400 bg-blue-50" : "border-slate-300 bg-slate-50/50 hover:border-slate-400 hover:bg-white",
            disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer",
          )}
        >
          {busy ? (
            <Loader2 className="h-7 w-7 animate-spin text-slate-500" />
          ) : (
            <UploadCloud className="h-7 w-7 text-slate-400" />
          )}
          <div className="mt-2 text-sm font-medium text-slate-800">
            {batching ? "Batch in progress…" : starting === "upload" ? "Uploading…" : busy ? "A run is in progress…" : "Drop up to 5 invoice PDFs"}
          </div>
          <div className="mt-0.5 text-xs text-slate-500">
            {busy
              ? "Uploads unlock when the current run finishes"
              : "or click to browse · .eml emails work too · max 10 MB each"}
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept="application/pdf,.pdf,message/rfc822,.eml"
            className="hidden"
            disabled={disabled}
            onChange={(e) => {
              handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </div>
        {(error ?? runError) && (
          <div className="mt-3">
            <ErrorNote message={error ?? runError} />
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-slate-800">
          <Sparkles className="h-4 w-4 text-amber-500" /> Quick Demo Samples
          {busy && (
            <span className="ml-auto inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-700">
              <Loader2 className="h-3 w-3 animate-spin" /> Run in progress
            </span>
          )}
        </div>
        <p className="mb-3 text-xs text-slate-500">
          Clicking a sample runs a built-in test PDF through the live pipeline (replaces current view). Samples use our
          seeded vendors; your own PDFs are checked against the same vendor master, so an unlisted vendor is rejected
          as <span className="num">UNKNOWN_VENDOR</span> by design. Earlier results stay under{" "}
          <span className="font-medium">Recent runs</span>.
        </p>
        <div className="flex flex-wrap gap-2">
          {highlighted.map((s) => (
            <button
              key={s.name}
              title={s.scenario ?? s.name}
              disabled={disabled}
              onClick={() => start(s.name, () => api.runSample(s.name))}
              className={cls(
                "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ring-1 ring-inset transition disabled:cursor-not-allowed disabled:opacity-50",
                TAG_STYLE[s.tag ?? ""] ?? "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50",
              )}
            >
              {starting === s.name ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileUp className="h-3.5 w-3.5" />}
              {s.label}
            </button>
          ))}
        </div>
        {others.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-100 pt-3 text-xs">
            <span className="text-slate-400">More:</span>
            {others.map((s) => (
              <button
                key={s.name}
                title={s.scenario ?? s.name}
                disabled={disabled}
                onClick={() => start(s.name, () => api.runSample(s.name))}
                className="text-slate-600 underline-offset-2 hover:text-slate-900 hover:underline disabled:cursor-not-allowed disabled:opacity-50"
              >
                {s.label}
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
