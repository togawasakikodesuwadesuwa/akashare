import axios from "axios";

const client = axios.create({
  baseURL: "/api",
  timeout: 30000,
});

export interface Strategy {
  strategy_id: string;
  label: string;
  timing_mode: string;
  core_weight: number | null;
  top_n: number;
  check_news: boolean;
  use_risk_filters: boolean;
}

export interface TimingSignal {
  key: string;
  label: string;
  ok: boolean | null;
  status: "green" | "red" | "unknown";
}

export interface TimingResponse {
  strategy_id: string;
  trade_date: string;
  exposure: number;
  exposure_pct: number;
  timing_mode: string;
  risk_on?: boolean;
  green_count?: number;
  valid_count?: number;
  signals: TimingSignal[];
}

export interface Holding {
  symbol: string;
  display_name: string;
  score: number | null;
  target_weight: number;
  reason: string | null;
}

export interface SignalsResponse {
  strategy_id: string;
  trade_date: string;
  trade_date_compact: string;
  total_weight: number;
  holdings: Holding[];
}

export interface BacktestReportMeta {
  name: string;
  start_date?: string;
  end_date?: string;
  signal_step?: number;
  init_cash?: number;
  mode?: string;
  note?: string;
}

export interface BacktestResult {
  strategy_id?: string;
  label: string;
  annual_return?: number;
  max_drawdown?: number;
  sharpe?: number;
  monthly_win_rate?: number;
  final_nav?: number;
  error?: string;
}

export interface NavPoint {
  trade_date: string;
  nav: number;
  drawdown: number;
}

export interface BacktestReport {
  meta: BacktestReportMeta;
  results: BacktestResult[];
  navSeries: Record<string, NavPoint[]>;
}

export interface BacktestListItem {
  name: string;
  modified_at: number;
  start_date?: string;
  end_date?: string;
  mode?: string;
}

export interface DataQualityReport {
  start_date?: string;
  end_date?: string;
  settings?: Record<string, unknown>;
  calendar_rows_upserted?: number;
  symbol_rows_upserted?: number;
  index_rows_upserted?: number;
  price_symbols_ok?: number;
  price_symbols_failed?: number;
  failed_examples?: Record<string, string>;
  _report_name?: string;
  _modified_at?: number;
}

export const api = {
  health: () => client.get<{ status: string; db_connected: boolean; db_error?: string }>("/health"),
  strategies: () => client.get<Strategy[]>("/strategies"),
  timing: (strategy: string, date?: string) =>
    client.get<TimingResponse>("/timing", { params: { strategy, date } }),
  latestSignals: (strategy: string) =>
    client.get<SignalsResponse>("/signals/latest", { params: { strategy } }),
  backtestList: () => client.get<BacktestListItem[]>("/reports/backtest"),
  backtestReport: (name: string) => client.get<BacktestReport>(`/reports/backtest/${name}`),
  dataQuality: () => client.get<DataQualityReport>("/reports/data-quality/latest"),
};

export function formatPct(value?: number, digits = 2): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "-";
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatNumber(value?: number): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "-";
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}
