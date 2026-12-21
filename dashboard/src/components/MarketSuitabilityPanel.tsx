import React from "react";

export function MarketSuitabilityPanel({ suitability }: { suitability: any }) {
  if (!suitability) return null;
  const status = suitability.status || "NO_TRADE";
  const badgeColor =
    status === "SUITABLE" ? "text-emerald-400 border-emerald-500/40 bg-emerald-500/10" :
    status === "WAITING_FOR_CONFIRMATION" ? "text-amber-300 border-amber-500/40 bg-amber-500/10" :
    "text-slate-300 border-slate-700 bg-slate-800/60";
  return (
    <div className={`p-3 rounded-lg border ${badgeColor} text-xs space-y-1`}>
      <div className="flex items-center justify-between font-semibold">
        <span>MARKET CONDITION STATUS</span>
        <span>{status}</span>
      </div>
      <p className="text-slate-400">{suitability.reason}</p>
      {suitability.spread_pips !== undefined && (
        <div className="text-slate-400">
          Last Spread: <span className="text-white font-mono">{suitability.spread_pips} pips</span> | Action: <span className="text-amber-300 font-mono">{suitability.execution_action || "NO_TRADE"}</span>
        </div>
      )}
    </div>
  );
}
