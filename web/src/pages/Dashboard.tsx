import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import HoldingsPie from "../components/HoldingsPie";
import TimingLights from "../components/TimingLights";
import { api, formatPct, type SignalsResponse, type Strategy, type TimingResponse } from "../api/client";

export default function Dashboard() {
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [strategyId, setStrategyId] = useState("v6");
  const [timing, setTiming] = useState<TimingResponse | null>(null);
  const [signals, setSignals] = useState<SignalsResponse | null>(null);
  const [signalError, setSignalError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.strategies().then((res) => setStrategies(res.data)).catch(() => {});
  }, []);

  useEffect(() => {
    setLoading(true);
    setSignalError(null);
    Promise.all([
      api.timing(strategyId).then((res) => setTiming(res.data)).catch(() => setTiming(null)),
      api
        .latestSignals(strategyId)
        .then((res) => setSignals(res.data))
        .catch((err) => {
          setSignals(null);
          setSignalError(err?.response?.data?.detail || "无法加载信号，请先运行 daily 任务");
        }),
    ]).finally(() => setLoading(false));
  }, [strategyId]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">策略仪表盘</h1>
          <p className="text-slate-500 mt-1">查看最新信号与择时闸门，T 日收盘算信号、T+1 执行</p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-slate-600">策略</label>
          <select
            className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
            value={strategyId}
            onChange={(e) => setStrategyId(e.target.value)}
          >
            {strategies.map((s) => (
              <option key={s.strategy_id} value={s.strategy_id}>
                {s.strategy_id} · {s.label}
              </option>
            ))}
            {strategies.length === 0 && <option value="v6">v6 · 省心守护90/10</option>}
          </select>
        </div>
      </div>

      {loading ? (
        <div className="text-slate-500">加载中...</div>
      ) : (
        <>
          <TimingLights timing={timing} />

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h2 className="text-lg font-semibold mb-4">持仓分布</h2>
              {signals ? (
                <>
                  <p className="text-sm text-slate-500 mb-2">
                    信号日 {signals.trade_date} · 总仓位 {formatPct(signals.total_weight)}
                  </p>
                  <HoldingsPie holdings={signals.holdings} />
                </>
              ) : (
                <div className="text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-4 text-sm">
                  {signalError}
                </div>
              )}
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h2 className="text-lg font-semibold mb-4">持仓明细</h2>
              {signals ? (
                <div className="overflow-x-auto">
                  <table className="min-w-full text-sm">
                    <thead className="text-slate-500 border-b">
                      <tr>
                        <th className="text-left py-2 font-medium">标的</th>
                        <th className="text-right py-2 font-medium">权重</th>
                      </tr>
                    </thead>
                    <tbody>
                      {signals.holdings.map((h) => (
                        <tr key={h.symbol} className="border-b border-slate-100">
                          <td className="py-2">
                            <div className="font-medium">{h.display_name}</div>
                            <div className="text-xs text-slate-400">{h.symbol}</div>
                          </td>
                          <td className="py-2 text-right">{formatPct(h.target_weight)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-sm text-slate-500">暂无持仓数据</p>
              )}
            </div>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 flex items-center justify-between">
            <p className="text-sm text-slate-600">想对比历史表现？查看回测报告与净值曲线。</p>
            <Link
              to="/backtest"
              className="text-sm font-medium text-brand-600 hover:text-brand-700"
            >
              前往回测对比 →
            </Link>
          </div>
        </>
      )}
    </div>
  );
}
