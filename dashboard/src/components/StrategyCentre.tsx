import React, { useEffect, useState } from "react";
import { StrategyCard } from "./StrategyCard";
import { StrategyDetail } from "./StrategyDetail";

export function StrategyCentre({ strategies: initialStrategies = [], token }: { strategies?: any[]; token?: string }) {
  const [strategies, setStrategies] = useState<any[]>(initialStrategies);
  const [selected, setSelected] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialStrategies && initialStrategies.length > 0) {
      setStrategies(initialStrategies);
      return;
    }
    if (!token) return;
    let cancelled = false;
    setLoading(true);
    fetch("/api/v1/saas/customer/strategies", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((data) => {
        if (!cancelled && Array.isArray(data?.strategies)) {
          setStrategies(data.strategies);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err?.message || "Failed to load strategy registry");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialStrategies, token]);

  return (
    <div className="space-y-5">
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col gap-3">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-white">BITDEX Strategy Centre (Read-Only)</h1>
            <p className="text-xs text-slate-400">
              Lifecycle: RESEARCH → VALIDATED → APPROVED → ENABLED • Market Type &amp; Strategy Style Separated • REAL TRADING — LOCKED
            </p>
          </div>
          <span className="px-3 py-1 rounded bg-rose-500/15 text-rose-300 border border-rose-500/40 text-xs font-semibold">
            NO SIMULATED PAPER TRADING • BROKER DEMO EXECUTION REQUIRES EXPLICIT APPROVAL
          </span>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="px-2.5 py-1 rounded bg-rose-500/10 text-rose-300 border border-rose-500/30 font-mono">
            BLK-01: BLOCKED (Exness Margin Precedence)
          </span>
          <span className="px-2.5 py-1 rounded bg-amber-500/10 text-amber-300 border border-amber-500/30 font-mono">
            BLK-04: PENDING (2026-12-30T20:05:45Z)
          </span>
          <span className="px-2.5 py-1 rounded bg-rose-500/10 text-rose-300 border border-rose-500/30 font-mono">
            BLK-05: LOCKED (experiment_lock authorized=false)
          </span>
        </div>
      </div>
      {loading && <div className="text-xs text-slate-400">Loading strategy registry...</div>}
      {error && <div className="text-xs text-rose-400">Registry unavailable: {error}</div>}
      {selected && <StrategyDetail strategy={selected} onClose={() => setSelected(null)} />}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {strategies.map((s) => (
          <StrategyCard key={s.strategy_id} strategy={s} onSelect={setSelected} />
        ))}
      </div>
    </div>
  );
}
