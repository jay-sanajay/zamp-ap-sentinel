"use client";

import { CloudOff, Loader2, RotateCw } from "lucide-react";
import { useEffect, useState } from "react";
import { API_URL, api, onConnection, type Connection } from "@/lib/api";

/** Global banner for Render cold starts and outages. Warms the API as soon as the app loads. */
export default function BackendStatusBanner() {
  const [state, setState] = useState<Connection>("unknown");
  const [since, setSince] = useState<number | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    const off = onConnection((c, info) => {
      setState(c);
      setSince(info.since);
      setLastError(info.lastError);
    });
    api.ping().catch(() => undefined); // wake a sleeping instance immediately
    return off;
  }, []);

  useEffect(() => {
    if (state !== "waking") return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [state]);

  async function retry() {
    setRetrying(true);
    try {
      await api.ping();
    } catch {
      /* banner stays */
    } finally {
      setRetrying(false);
    }
  }

  if (state === "waking") {
    const secs = since ? Math.max(0, Math.round((now - since) / 1000)) : 0;
    return (
      <div className="sticky top-0 z-30 flex items-center gap-3 border-b border-amber-200 bg-amber-50 px-8 py-2.5 text-sm text-amber-900">
        <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
        <div className="min-w-0">
          <span className="font-medium">Waking up the backend…</span>{" "}
          The API sleeps when idle on the free hosting tier, so the first request can take up to a minute. Retrying
          automatically <span className="num">({secs}s)</span>.
        </div>
        <button
          onClick={retry}
          disabled={retrying}
          className="ml-auto inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-white px-3 py-1 text-xs font-medium text-amber-900 ring-1 ring-inset ring-amber-300 hover:bg-amber-100 disabled:opacity-60"
        >
          <RotateCw className={retrying ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} /> Retry now
        </button>
      </div>
    );
  }

  if (state === "offline") {
    return (
      <div className="sticky top-0 z-30 flex items-center gap-3 border-b border-rose-200 bg-rose-50 px-8 py-2.5 text-sm text-rose-800">
        <CloudOff className="h-4 w-4 shrink-0" />
        <div className="flex-1">
          <span className="font-medium">Can&apos;t reach the API</span> at <span className="num">{API_URL}</span>.
          {lastError ? <span className="text-rose-600"> ({lastError})</span> : null} Your data is safe; nothing was submitted.
        </div>
        <button
          onClick={retry}
          disabled={retrying}
          className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1 text-xs font-medium text-rose-800 ring-1 ring-inset ring-rose-300 hover:bg-rose-100 disabled:opacity-60"
        >
          <RotateCw className={retrying ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} /> Retry
        </button>
      </div>
    );
  }

  return null;
}
