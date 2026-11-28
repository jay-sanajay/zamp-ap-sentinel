"use client";

import { AlertTriangle, CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { RunStatus, StageStatus } from "@/lib/api";
import { cls } from "@/lib/format";

const STATUS_STYLE: Record<string, string> = {
  APPROVED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  NEEDS_REVIEW: "bg-amber-50 text-amber-800 ring-amber-600/25",
  REJECTED: "bg-rose-50 text-rose-700 ring-rose-600/20",
  PROCESSING: "bg-blue-50 text-blue-700 ring-blue-600/20",
  OPEN: "bg-sky-50 text-sky-700 ring-sky-600/20",
  PARTIALLY_INVOICED: "bg-violet-50 text-violet-700 ring-violet-600/20",
  CLOSED: "bg-slate-100 text-slate-600 ring-slate-500/20",
  SUSPENDED: "bg-rose-50 text-rose-700 ring-rose-600/20",
};

export function StatusPill({ status, size = "sm" }: { status: RunStatus | string; size?: "sm" | "lg" }) {
  return (
    <span
      className={cls(
        "inline-flex items-center gap-1.5 rounded-full font-medium ring-1 ring-inset whitespace-nowrap",
        size === "lg" ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-xs",
        STATUS_STYLE[status] ?? "bg-slate-100 text-slate-700 ring-slate-500/20",
      )}
    >
      <span
        className={cls(
          "h-1.5 w-1.5 rounded-full",
          status === "APPROVED" && "bg-emerald-500",
          status === "NEEDS_REVIEW" && "bg-amber-500",
          (status === "REJECTED" || status === "SUSPENDED") && "bg-rose-500",
          status === "PROCESSING" && "bg-blue-500 animate-pulse",
          !["APPROVED", "NEEDS_REVIEW", "REJECTED", "SUSPENDED", "PROCESSING"].includes(status) && "bg-slate-400",
        )}
      />
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function StageIcon({ status }: { status: StageStatus }) {
  switch (status) {
    case "PASSED":
      return <CheckCircle2 className="h-5 w-5 text-emerald-600" />;
    case "WARNING":
      return <AlertTriangle className="h-5 w-5 text-amber-500" />;
    case "FAILED":
      return <XCircle className="h-5 w-5 text-rose-600" />;
    case "RUNNING":
      return <Loader2 className="h-5 w-5 animate-spin text-blue-600" />;
    default:
      return <Circle className="h-5 w-5 text-slate-300" />;
  }
}

export function ConfidenceBadge({ value }: { value: number | undefined }) {
  if (value === undefined) return <span className="text-xs text-slate-400">—</span>;
  const pct = Math.round(value * 100);
  const tone =
    value >= 0.9
      ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
      : value >= 0.7
        ? "bg-amber-50 text-amber-800 ring-amber-600/25"
        : "bg-rose-50 text-rose-700 ring-rose-600/20";
  return <span className={cls("num rounded px-1.5 py-0.5 text-[11px] ring-1 ring-inset", tone)}>{pct}%</span>;
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cls("rounded-xl border border-slate-200 bg-white shadow-sm", className)}>{children}</div>;
}

export function CardHeader({ title, icon, right }: { title: string; icon?: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
      <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
        {icon}
        {title}
      </div>
      {right}
    </div>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: ReactNode }) {
  return (
    <div className="mb-6 flex items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

export function Button({
  children,
  onClick,
  variant = "secondary",
  disabled,
  type = "button",
  className,
  title,
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "success" | "danger" | "ghost";
  disabled?: boolean;
  type?: "button" | "submit";
  className?: string;
  title?: string;
}) {
  const styles = {
    primary: "bg-slate-900 text-white hover:bg-slate-800",
    secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50",
    success: "bg-emerald-600 text-white hover:bg-emerald-500",
    danger: "bg-rose-600 text-white hover:bg-rose-500",
    ghost: "text-slate-600 hover:bg-slate-100",
  }[variant];
  return (
    <button
      type={type}
      title={title}
      onClick={onClick}
      disabled={disabled}
      className={cls(
        "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50",
        styles,
        className,
      )}
    >
      {children}
    </button>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
      {message}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-4 py-10 text-center text-sm text-slate-500">{children}</div>;
}
