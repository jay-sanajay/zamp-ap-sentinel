"use client";

import { Brain, Globe2, Loader2, Building2, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { RESET_EVENT } from "@/components/Sidebar";
import { Card, Empty, ErrorNote, PageHeader } from "@/components/ui";
import { api, type Policy, type Vendor } from "@/lib/api";
import { when } from "@/lib/format";

export default function Policies() {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [vendors, setVendors] = useState<Record<number, Vendor>>({});
  const [deleting, setDeleting] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      const [p, v] = await Promise.all([api.policies(), api.vendors()]);
      setPolicies(p);
      setVendors(Object.fromEntries(v.map((x) => [x.id, x])));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    load();
    window.addEventListener(RESET_EVENT, load);
    return () => window.removeEventListener(RESET_EVENT, load);
  }, [load]);

  async function remove(id: number) {
    setDeleting(id);
    try {
      await api.deletePolicy(id);
      setPolicies((ps) => ps.filter((p) => p.id !== id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(null);
    }
  }

  return (
    <>
      <PageHeader
        title="Learned Policies"
        subtitle="Feedback memory: plain-English rules taught by AP managers during review, parsed into structured overrides the engine applies on future runs."
      />
      <ErrorNote message={error} />

      {loaded && policies.length === 0 ? (
        <Card>
          <Empty>
            <Brain className="mx-auto mb-2 h-7 w-7 text-slate-300" />
            No learned rules yet. Run the <span className="font-medium">Freight Variance</span> sample and teach one from the
            review panel.
          </Empty>
        </Card>
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Rule (plain English)</th>
                  <th className="px-4 py-2.5 font-medium">Applies to</th>
                  <th className="px-4 py-2.5 font-medium">Parsed override (JSON)</th>
                  <th className="px-4 py-2.5 font-medium">Taught</th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 align-top">
                {policies.map((p) => (
                  <tr key={p.id}>
                    <td className="min-w-[200px] px-4 py-3 text-[15px] leading-relaxed text-slate-900">
                      “{p.rule_text}” <span className="num text-xs text-slate-400">#{p.id}</span>
                    </td>
                    <td className="min-w-[170px] px-4 py-3">
                      {p.vendor_id ? (
                        <span className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">
                          <Building2 className="h-3 w-3 shrink-0" /> {vendors[p.vendor_id]?.legal_name ?? `Vendor #${p.vendor_id}`}
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                          <Globe2 className="h-3 w-3" /> All vendors
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <pre className="max-w-md font-mono whitespace-pre-wrap break-words rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-100">
                        {JSON.stringify(p.structured_override, null, 2)}
                      </pre>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                      <span className="num">{p.created_by}</span>
                      <br />
                      {when(p.created_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        onClick={() => remove(p.id)}
                        disabled={deleting === p.id}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-rose-50 hover:text-rose-700"
                      >
                        {deleting === p.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}
