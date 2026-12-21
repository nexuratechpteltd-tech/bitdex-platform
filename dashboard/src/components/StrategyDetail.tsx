import React from "react";
import { StrategyStatusBadge } from "./StrategyStatusBadge";
import { StrategyPerformance } from "./StrategyPerformance";
import { MarketSuitabilityPanel } from "./MarketSuitabilityPanel";

export function StrategyDetail({ strategy, onClose }: { strategy: any; onClose: () => void }) {
  if (!strategy) return null;
  const rp = strategy.risk_profile || {};
  return (
    <div className="bg-slate-900 border border-cyan-500/40 rounded-xl p-5 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs font-mono text-cyan-400">{strategy.strategy_number} • {strategy.strategy_id} (v{strategy.version})</div>
          <h2 className="text-lg font-bold text-white">{strategy.name}</h2>
        </div>
        <div className="flex items-center gap-2">
          <StrategyStatusBadge status={strategy.lifecycle_status} />
          <button onClick={onClose} className="px-3 py-1 rounded bg-slate-800 text-slate-300 text-xs hover:bg-slate-700">Close</button>
        </div>
      </div>
      <StrategyPerformance backtest={strategy.historical_backtest} />
      <MarketSuitabilityPanel suitability={strategy.market_suitability} />
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs bg-slate-950 p-3 rounded border border-slate-800">
        <div><span className="text-slate-400">Max Risk/Trade:</span> <span className="text-white font-mono">${rp.max_risk_per_trade_usd} ({rp.max_risk_per_trade_pct}%)</span></div>
        <div><span className="text-slate-400">Max Open Pos:</span> <span className="text-white font-mono">{rp.max_open_positions}</span></div>
        <div><span className="text-slate-400">Max Stop:</span> <span className="text-white font-mono">{rp.max_stop_pips} pips</span></div>
        <div><span className="text-slate-400">Post-SL Cooldown:</span> <span className="text-white font-mono">{rp.post_sl_cooldown_bars} H1 bars</span></div>
      </div>
      <div className="p-3 rounded bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200">
        <b>Execution Control Status:</b> {strategy.execution_policy_label} — Manual and Automatic execution controls are locked until lifecycle reaches <b>APPROVED</b>.
      </div>
    </div>
  );
}
