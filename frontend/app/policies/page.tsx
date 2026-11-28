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
        <div className="grid gap-4 lg:grid-cols-2">
          {policies.map((p) => (
            <Card key={p.id} className="flex flex-col">
              <div className="flex items-start justify-between gap-3 px-4 pt-4">
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  {p.vendor_id ? (
                    <span className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                      <Building2 className="h-3 w-3" /> {vendors[p.vendor_id]?.legal_name ?? `Vendor #${p.vendor_id}`}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                      <Globe2 className="h-3 w-3" /> All vendors
                    </span>
                  )}
                  <span className="num">#{p.id}</span>
                </div>
                <button
                  onClick={() => remove(p.id)}
                  disabled={deleting === p.id}
                  className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-rose-50 hover:text-rose-700"
                >
                  {deleting === p.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                  Delete
                </button>
              </div>
              <p className="px-4 pt-2 text-[15px] leading-relaxed text-slate-900">“{p.rule_text}”</p>
              <pre className="num mx-4 mt-3 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-100">
                {JSON.stringify(p.structured_override, null, 2)}
              </pre>
              <div className="mt-auto px-4 py-3 text-xs text-slate-500">
                Taught by <span className="num">{p.created_by}</span> · {when(p.created_at)}
              </div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
