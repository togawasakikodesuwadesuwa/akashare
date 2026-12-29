import type { BacktestListItem } from "../api/client";

interface Props {
  items: BacktestListItem[];
  value: string;
  onChange: (name: string) => void;
}

export default function ReportPicker({ items, value, onChange }: Props) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center gap-2">
      <label className="text-sm font-medium text-slate-700 shrink-0">选择报告</label>
      <select
        className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white min-w-[320px]"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {items.map((item) => (
          <option key={item.name} value={item.name}>
            {item.name}
            {item.start_date && item.end_date ? ` (${item.start_date} ~ ${item.end_date})` : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
