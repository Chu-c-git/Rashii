import { useEffect, useState } from "react";
import { getHealth } from "./api/client";
import AppShell from "./components/layout/AppShell";
import RentMap from "./components/map/RentMap";
import EstimatePanel, { type ApiStatus } from "./components/panel/EstimatePanel";
import "./index.css";

// 對應網址 /ui_test：地圖動態調整與 RWD 視窗的測試頁

export default function App() {
  const [apiStatus, setApiStatus] = useState<ApiStatus>("checking");

  useEffect(() => {
    getHealth()
      .then(() => setApiStatus("ok"))
      .catch(() => setApiStatus("error"));
  }, []);

  return <AppShell map={<RentMap />} panel={<EstimatePanel apiStatus={apiStatus} />} />;
}
