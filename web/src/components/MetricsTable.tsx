import type { BacktestResult } from "../api/client";
import { formatNumber, formatPct } from "../api/client";

interface Props {
  results: BacktestResult[];
  highlightIds?: string[];
}

export default function MetricsTable({ results, highlightIds = ["v6", "benchmark"] }: Props) {
  return (
    <div className="overflow-x-auto bg-white rounded-xl border border-slate-200">
      <table className="min-w-full text-sm">
        <thead className="bg-slate-50 text-slate-600">
          <tr>
            <th className="text-left px-4 py-3 font-medium">策略</th>
            <th className="text-right px-4 py-3 font-medium">年化收益</th>
            <th className="text-right px-4 py-3 font-medium">最大回撤</th>
            <th className="text-right px-4 py-3 font-medium">夏普</th>
            <th className="text-right px-4 py-3 font-medium">月胜率</th>
            <th className="text-right px-4 py-3 font-medium">期末净值</th>
          </tr>
        </thead>
        <tbody>
          {results.map((row) => {
            const highlighted = highlightIds.includes(row.strategy_id || "");
            return (
              <tr
                key={row.label}
                className={`border-t border-slate-100 ${highlighted ? "bg-brand-50" : ""}`}
              >
                <td className="px-4 py-3 font-medium">{row.label}</td>
                {row.error ? (
                  <td colSpan={5} className="px-4 py-3 text-red-600">
                    {row.error}
                  </td>
                ) : (
                  <>
                    <td className="px-4 py-3 text-right">{formatPct(row.annual_return)}</td>
                    <td className="px-4 py-3 text-right">{formatPct(row.max_drawdown)}</td>
                    <td className="px-4 py-3 text-right">
                      {row.sharpe !== undefined ? row.sharpe.toFixed(2) : "-"}
                    </td>
                    <td className="px-4 py-3 text-right">{formatPct(row.monthly_win_rate)}</td>
                    <td className="px-4 py-3 text-right">{formatNumber(row.final_nav)}</td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
