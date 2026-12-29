import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import Backtest from "./pages/Backtest";
import Dashboard from "./pages/Dashboard";
import DataQuality from "./pages/DataQuality";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="backtest" element={<Backtest />} />
          <Route path="data-quality" element={<DataQuality />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
