import { NavLink, Outlet } from "react-router-dom";
import { useEffect, useState } from "react";
import { api } from "../api/client";

const navItems = [
  { to: "/", label: "首页", end: true },
  { to: "/backtest", label: "回测对比", end: false },
  { to: "/data-quality", label: "数据状态", end: false },
];

export default function Layout() {
  const [dbOk, setDbOk] = useState<boolean | null>(null);

  useEffect(() => {
    api.health()
      .then((res) => setDbOk(res.data.db_connected))
      .catch(() => setDbOk(false));
  }, []);

  return (
    <div className="min-h-screen flex">
      <aside className="w-56 bg-slate-900 text-white flex flex-col shrink-0">
        <div className="p-5 border-b border-slate-700">
          <h1 className="text-lg font-semibold">AkShare 量化</h1>
          <p className="text-xs text-slate-400 mt-1">报告可视化仪表盘</p>
        </div>
        <nav className="flex-1 p-3 space-y-1">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `block px-3 py-2 rounded-lg text-sm transition-colors ${
                  isActive ? "bg-brand-600 text-white" : "text-slate-300 hover:bg-slate-800"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="p-4 border-t border-slate-700 text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-full ${
                dbOk === null ? "bg-yellow-400" : dbOk ? "bg-green-400" : "bg-red-400"
              }`}
            />
            {dbOk === null ? "检测中..." : dbOk ? "数据库已连接" : "数据库未连接"}
          </div>
        </div>
      </aside>
      <main className="flex-1 overflow-auto">
        <div className="max-w-7xl mx-auto p-6">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
