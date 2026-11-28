"use client";

import { BookOpen, Brain, LayoutDashboard, Loader2, RotateCcw, ScanLine, ShieldCheck, Workflow } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, onConnection, type Health } from "@/lib/api";
import { cls } from "@/lib/format";
import { resetRunner } from "@/lib/runner";

const NAV = [
  { href: "/", label: "Run Invoice", icon: ScanLine },
  { href: "/dashboard", label: "AP Dashboard", icon: LayoutDashboard },
  { href: "/ledger", label: "Procurement Ledger", icon: BookOpen },
  { href: "/policies", label: "Learned Policies", icon: Brain },
  { href: "/process", label: "Process Map", icon: Workflow },
];

export const RESET_EVENT = "ap-sentinel:reset";

export default function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetMsg, setResetMsg] = useState<string | null>(null);

  useEffect(() => {
    let loaded = false;
    const load = () =>
      api
        .health()
        .then((h) => {
          loaded = true;
          setHealth(h);
          setOffline(false);
        })
        .catch(() => setOffline(true));
    load();
    // Refresh engine info once the API comes back from a cold start or outage.
    return onConnection((c) => {
      if (c === "online" && !loaded) load();
    });
  }, []);

  useEffect(() => {
    if (!confirming) return;
    const t = setTimeout(() => setConfirming(false), 4000);
    return () => clearTimeout(t);
  }, [confirming]);

  async function reset() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    setResetting(true);
    setResetMsg(null);
    try {
      await api.resetDemo();
      resetRunner();
      window.dispatchEvent(new Event(RESET_EVENT));
      setResetMsg("Demo state restored");
      router.push("/");
    } catch (e) {
      setResetMsg(`Reset failed: ${(e as Error).message}`);
    } finally {
      setResetting(false);
      setTimeout(() => setResetMsg(null), 3500);
    }
  }

  return (
    <aside className="fixed inset-y-0 left-0 z-20 flex w-60 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-100 px-5 py-5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900">
          <ShieldCheck className="h-4.5 w-4.5 text-white" />
        </div>
        <div>
          <div className="text-sm font-semibold tracking-tight text-slate-900">AP Sentinel</div>
          <div className="text-[11px] text-slate-500">Autonomous invoice control</div>
        </div>
      </div>

      <nav className="flex-1 space-y-0.5 px-3 py-4">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={cls(
                "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
                active ? "bg-slate-100 text-slate-900" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900",
              )}
            >
              <Icon className={cls("h-4 w-4", active ? "text-slate-900" : "text-slate-400")} />
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="space-y-3 border-t border-slate-100 p-4">
        <div className="rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-relaxed text-slate-500">
          {offline ? (
            <span className="flex items-center gap-2 text-xs font-medium text-rose-600">
              <span className="h-2 w-2 rounded-full bg-rose-500" /> Backend unreachable
            </span>
          ) : health ? (
            <>
              <div className="mb-1.5 flex items-center gap-2 text-xs font-medium text-slate-800">
                <span
                  className={cls(
                    "h-2 w-2 rounded-full",
                    health.llm_engine === "gemini" ? "bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.15)]" : "bg-slate-400",
                  )}
                />
                {health.llm_engine === "gemini" ? `Gemini · ${health.billing_tier}` : "Offline engine (no API key)"}
              </div>
              <div className="flex items-center justify-between">
                <span>Engine</span>
                <span className="num text-slate-700">{health.llm_engine === "gemini" ? "Gemini" : "Offline"}</span>
              </div>
              {health.llm_engine === "gemini" && (
                <div className="flex items-center justify-between">
                  <span>Model</span>
                  <span className="num truncate pl-2 text-slate-700">{health.models.extraction}</span>
                </div>
              )}
              <div className="flex items-center justify-between">
                <span>Billing</span>
                <span className="font-medium text-emerald-700">{health.billing_tier}</span>
              </div>
            </>
          ) : (
            "Connecting…"
          )}
        </div>
        <button
          onClick={reset}
          disabled={resetting}
          className={cls(
            "flex w-full items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-medium ring-1 ring-inset transition",
            confirming
              ? "bg-rose-600 text-white ring-rose-600 hover:bg-rose-500"
              : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50",
          )}
        >
          {resetting ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCcw className="h-4 w-4" />}
          {confirming ? "Click again to confirm" : "Reset Demo State"}
        </button>
        {resetMsg && <div className="text-center text-[11px] text-slate-500">{resetMsg}</div>}
      </div>
    </aside>
  );
}
