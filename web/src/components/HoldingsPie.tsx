import { Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { Holding } from "../api/client";

const COLORS = ["#2563eb", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"];

interface Props {
  holdings: Holding[];
}

function isIndex(symbol: string): boolean {
  return symbol.startsWith("IDX:");
}

export default function HoldingsPie({ holdings }: Props) {
  const indexWeight = holdings.filter((h) => isIndex(h.symbol)).reduce((s, h) => s + h.target_weight, 0);
  const stockWeight = holdings.filter((h) => !isIndex(h.symbol)).reduce((s, h) => s + h.target_weight, 0);

  const summary = [
    { name: "指数核心", value: indexWeight },
    { name: "个股卫星", value: stockWeight },
  ].filter((x) => x.value > 0);

  const detail = holdings.map((h) => ({
    name: h.display_name,
    value: h.target_weight,
  }));

  const data = detail.length > 0 ? detail : summary;

  if (data.length === 0) {
    return <div className="text-slate-500 text-sm">暂无持仓</div>;
  }

  return (
    <ResponsiveContainer width="100%" height={280}>
      <PieChart>
        <Pie
          data={data}
          dataKey="value"
          nameKey="name"
          cx="50%"
          cy="50%"
          outerRadius={95}
          label={({ name, percent }) => `${name} ${(percent * 100).toFixed(1)}%`}
        >
          {data.map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip formatter={(v: number) => `${(v * 100).toFixed(2)}%`} />
        <Legend />
      </PieChart>
    </ResponsiveContainer>
  );
}
