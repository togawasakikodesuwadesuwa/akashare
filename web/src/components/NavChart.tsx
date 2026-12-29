import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { BacktestReport } from "../api/client";
import { formatNumber } from "../api/client";

const SERIES_COLORS: Record<string, string> = {
  v1: "#64748b",
  v2: "#2563eb",
  v4: "#8b5cf6",
  v5: "#10b981",
  v6: "#f59e0b",
  benchmark: "#ef4444",
};

interface Props {
  report: BacktestReport;
}

export default function NavChart({ report }: Props) {
  const series = report.navSeries;
  const ids = Object.keys(series);
  if (ids.length === 0) {
    return <div className="text-slate-500 text-sm p-4">暂无净值曲线数据</div>;
  }

  const dateSet = new Set<string>();
  ids.forEach((id) => series[id].forEach((p) => dateSet.add(p.trade_date)));
  const dates = Array.from(dateSet).sort();

  const chartData = dates.map((date) => {
    const row: Record<string, string | number> = { trade_date: date };
    ids.forEach((id) => {
      const point = series[id].find((p) => p.trade_date === date);
      if (point) row[id] = point.nav;
    });
    return row;
  });

  const labelMap = new Map(
    report.results.map((r) => [r.strategy_id || r.label, r.label]),
  );

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <h3 className="text-base font-semibold mb-4">净值曲线</h3>
      <ResponsiveContainer width="100%" height={360}>
        <LineChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="trade_date" tick={{ fontSize: 11 }} minTickGap={40} />
          <YAxis tickFormatter={(v) => formatNumber(v)} tick={{ fontSize: 11 }} />
          <Tooltip formatter={(v: number) => formatNumber(v)} />
          <Legend />
          {ids.map((id) => (
            <Line
              key={id}
              type="monotone"
              dataKey={id}
              name={labelMap.get(id) || id}
              stroke={SERIES_COLORS[id] || "#334155"}
              dot={false}
              strokeWidth={2}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
