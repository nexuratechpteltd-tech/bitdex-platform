import React from "react";

export function StrategyStatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    RESEARCH: "bg-amber-500/15 text-amber-300 border-amber-500/40",
    VALIDATED: "bg-sky-500/15 text-sky-300 border-sky-500/40",
    APPROVED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
    ENABLED: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
    RETIRED_RESEARCH: "bg-slate-700/40 text-slate-400 border-slate-600",
  };
  return (
    <span className={`px-2.5 py-0.5 text-xs font-semibold rounded border ${styles[status] || styles.RESEARCH}`}>
      {status}
    </span>
  );
}
