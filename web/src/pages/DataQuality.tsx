import { useEffect, useState } from "react";
import { api, type DataQualityReport } from "../api/client";

function formatTime(ts?: number): string {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString("zh-CN");
}

export default function DataQuality() {
  const [report, setReport] = useState<DataQualityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .dataQuality()
      .then((res) => setReport(res.data))
      .catch((err) => {
        setReport(null);
        setError(err?.response?.data?.detail || "暂无数据质量报告");
      })
      .finally(() => setLoading(false));
  }, []);

  const failedExamples = report?.failed_examples
    ? Object.entries(report.failed_examples).slice(0, 10)
    : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">数据状态</h1>
        <p className="text-slate-500 mt-1">最近一次 update_data 的入库结果（已脱敏）</p>
      </div>

      {loading && <div className="text-slate-500">加载中...</div>}
      {error && !loading && (
        <div className="text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-4 text-sm">
          {error}
        </div>
      )}

      {report && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="报告文件" value={report._report_name || "-"} />
            <StatCard label="更新时间" value={formatTime(report._modified_at)} />
            <StatCard
              label="数据区间"
              value={
                report.start_date && report.end_date
                  ? `${report.start_date} ~ ${report.end_date}`
                  : "-"
              }
            />
            <StatCard
              label="行情成功/失败"
              value={`${report.price_symbols_ok ?? 0} / ${report.price_symbols_failed ?? 0}`}
            />
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h2 className="text-lg font-semibold mb-4">入库统计</h2>
            <dl className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
              <div>
                <dt className="text-slate-500">交易日历</dt>
                <dd className="text-xl font-semibold mt-1">{report.calendar_rows_upserted ?? 0}</dd>
              </div>
              <div>
                <dt className="text-slate-500">股票代码</dt>
                <dd className="text-xl font-semibold mt-1">{report.symbol_rows_upserted ?? 0}</dd>
              </div>
              <div>
                <dt className="text-slate-500">指数行情</dt>
                <dd className="text-xl font-semibold mt-1">{report.index_rows_upserted ?? 0}</dd>
              </div>
            </dl>
          </div>

          {report.settings && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h2 className="text-lg font-semibold mb-4">运行配置（脱敏）</h2>
              <pre className="text-xs bg-slate-50 rounded-lg p-4 overflow-x-auto">
                {JSON.stringify(report.settings, null, 2)}
              </pre>
            </div>
          )}

          {failedExamples.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h2 className="text-lg font-semibold mb-4">失败样例（最多 10 条）</h2>
              <div className="space-y-3">
                {failedExamples.map(([symbol, msg]) => (
                  <div key={symbol} className="text-sm border-b border-slate-100 pb-2">
                    <span className="font-mono font-medium text-red-600">{symbol}</span>
                    <p className="text-slate-600 mt-1 break-all">{msg.slice(0, 200)}...</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <div className="text-sm text-slate-500">{label}</div>
      <div className="text-base font-semibold mt-1 break-all">{value}</div>
    </div>
  );
}
