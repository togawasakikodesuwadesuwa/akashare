import { useEffect, useState } from "react";
import DrawdownChart from "../components/DrawdownChart";
import MetricsTable from "../components/MetricsTable";
import NavChart from "../components/NavChart";
import ReportPicker from "../components/ReportPicker";
import { api, type BacktestListItem, type BacktestReport } from "../api/client";

export default function Backtest() {
  const [items, setItems] = useState<BacktestListItem[]>([]);
  const [selected, setSelected] = useState("");
  const [report, setReport] = useState<BacktestReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .backtestList()
      .then((res) => {
        setItems(res.data);
        if (res.data.length > 0) setSelected(res.data[0].name);
      })
      .catch(() => setError("无法加载报告列表"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selected) return;
    setLoading(true);
    api
      .backtestReport(selected)
      .then((res) => {
        setReport(res.data);
        setError(null);
      })
      .catch(() => {
        setReport(null);
        setError("报告加载失败");
      })
      .finally(() => setLoading(false));
  }, [selected]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">回测对比</h1>
        <p className="text-slate-500 mt-1">查看策略历史净值、回撤与关键指标</p>
      </div>

      {items.length > 0 ? (
        <ReportPicker items={items} value={selected} onChange={setSelected} />
      ) : (
        <div className="text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-4 text-sm">
          reports/ 目录下暂无回测报告。请先运行：
          <code className="block mt-2 bg-white px-2 py-1 rounded">
            python -m jobs.run_backtest_compare --offline
          </code>
        </div>
      )}

      {report?.meta.mode === "timing_only_offline" && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg p-4 text-sm">
          <strong>提示：</strong>
          {report.meta.note || "本报告仅包含择时层对比（沪深300收益 × 仓位闸门），不含选股 Alpha。"}
        </div>
      )}

      {loading && <div className="text-slate-500">加载中...</div>}
      {error && <div className="text-red-600 text-sm">{error}</div>}

      {report && !loading && (
        <>
          <MetricsTable results={report.results} />
          <NavChart report={report} />
          <DrawdownChart report={report} />
        </>
      )}
    </div>
  );
}
