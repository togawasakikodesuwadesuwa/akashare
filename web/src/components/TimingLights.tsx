import type { TimingResponse } from "../api/client";

interface Props {
  timing: TimingResponse | null;
}

export default function TimingLights({ timing }: Props) {
  if (!timing) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-6 text-slate-500">
        暂无择时数据
      </div>
    );
  }

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-6">
      <div className="flex items-start justify-between gap-4 mb-6">
        <div>
          <h2 className="text-lg font-semibold">择时闸门</h2>
          <p className="text-sm text-slate-500 mt-1">
            模式 {timing.timing_mode.toUpperCase()} · 信号日 {timing.trade_date}
          </p>
        </div>
        <div className="text-right">
          <div className="text-3xl font-bold text-brand-600">{timing.exposure_pct}%</div>
          <div className="text-sm text-slate-500">建议总仓位</div>
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {timing.signals.map((sig) => (
          <div
            key={sig.key}
            className={`rounded-lg border p-4 ${
              sig.status === "green"
                ? "border-green-200 bg-green-50"
                : sig.status === "red"
                  ? "border-red-200 bg-red-50"
                  : "border-slate-200 bg-slate-50"
            }`}
          >
            <div className="flex items-center gap-2 mb-2">
              <span
                className={`w-3 h-3 rounded-full ${
                  sig.status === "green"
                    ? "bg-green-500"
                    : sig.status === "red"
                      ? "bg-red-500"
                      : "bg-slate-400"
                }`}
              />
              <span className="text-sm font-medium">{sig.label}</span>
            </div>
            <p className="text-xs text-slate-600">
              {sig.ok === true ? "通过" : sig.ok === false ? "未通过" : "数据不足"}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
