import React from "react";
import { StrategyStatusBadge } from "./StrategyStatusBadge";
import { MarketSuitabilityPanel } from "./MarketSuitabilityPanel";
import { StrategyPerformance } from "./StrategyPerformance";

export function StrategyCard({ strategy, onSelect }: { strategy: any; onSelect: (s: any) => void }) {
  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3 hover:border-cyan-500/40 transition">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-xs font-mono text-cyan-400">{strategy.strategy_number} • {strategy.strategy_id} (v{strategy.version})</div>
          <h3 className="text-base font-bold text-white">{strategy.name}</h3>
        </div>
        <StrategyStatusBadge status={strategy.lifecycle_status} />
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <span className="px-2 py-0.5 bg-slate-800 rounded text-slate-300">Market Type: <b>{strategy.market_type}</b></span>
        <span className="px-2 py-0.5 bg-slate-800 rounded text-slate-300">Style: <b>{strategy.strategy_style}</b></span>
        <span className="px-2 py-0.5 bg-slate-800 rounded text-slate-300">Instruments: <b>{(strategy.supported_instruments || []).join(", ")}</b></span>
        <span className="px-2 py-0.5 bg-slate-800 rounded text-slate-300">Directions: <b>{(strategy.direction_support || []).join("/")}</b></span>
      </div>
      <StrategyPerformance backtest={strategy.historical_backtest} />
      <MarketSuitabilityPanel suitability={strategy.market_suitability} />
      <div className="flex items-center justify-between pt-2 border-t border-slate-800 text-xs">
        <span className="text-amber-300/90 font-medium">Execution Unavailable — Pending Explicit Broker DEMO Approval</span>
        <button onClick={() => onSelect(strategy)} className="px-3 py-1.5 rounded bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 hover:bg-cyan-500/30 font-semibold">
          Inspect Details
        </button>
      </div>
    </div>
  );
}
