import React from "react";

export function StrategyPerformance({ backtest }: { backtest: any }) {
  if (!backtest) return null;
  const oos = backtest.oos_3_folds || {};
  const hold = backtest.holdout_6m || {};
  const ls = backtest.long_short_split || {};
  return (
    <div className="bg-slate-900/70 border border-slate-800 rounded-lg p-3 space-y-2 text-xs">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-cyan-400">{backtest.label || "HISTORICAL BACKTEST"}</span>
        <span className="text-slate-400 font-mono">95% CI (R): [{(backtest.bootstrap_95_ci_r || [])[0]}, {(backtest.bootstrap_95_ci_r || [])[1]}]</span>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <div className="p-2 bg-slate-950 rounded border border-slate-800">
          <div className="text-slate-400">OOS (3 Folds) Net</div>
          <div className={`font-mono font-bold ${oos.net_pnl_usd >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
            ${oos.net_pnl_usd} ({oos.trades} trades, PF {oos.profit_factor})
          </div>
        </div>
        <div className="p-2 bg-slate-950 rounded border border-slate-800">
          <div className="text-slate-400">Holdout (6M) Net</div>
          <div className={`font-mono font-bold ${hold.net_pnl_usd >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
            ${hold.net_pnl_usd} ({hold.trades} trades, PF {hold.profit_factor})
          </div>
        </div>
        <div className="p-2 bg-slate-950 rounded border border-slate-800">
          <div className="text-slate-400">OOS Win Rate / Max DD</div>
          <div className="font-mono text-white">{oos.win_rate_pct}% / ${oos.max_dd_usd}</div>
        </div>
        <div className="p-2 bg-slate-950 rounded border border-slate-800">
          <div className="text-slate-400">Long vs Short Trades</div>
          <div className="font-mono text-white">L: {ls.long_trades} (${ls.long_net_usd}) | S: {ls.short_trades} (${ls.short_net_usd})</div>
        </div>
      </div>
    </div>
  );
}
