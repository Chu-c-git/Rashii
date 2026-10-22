import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";

// 兩個頁面各自 lazy 載入，樣式也只隨各自的 chunk 載入，互不干擾：
// - /ui_test：原本的地圖 + 面板畫面，保留用來測試地圖與 RWD 視窗調整
// - 其他路徑：前端 prototype（暫時版本，之後會調整）
const UiTestApp = lazy(() => import("./App"));
const PrototypeApp = lazy(() => import("./prototype/PrototypeApp"));

const isUiTest = window.location.pathname.replace(/\/+$/, "").endsWith("/ui_test");
const Page = isUiTest ? UiTestApp : PrototypeApp;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Suspense fallback={null}>
      <Page />
    </Suspense>
  </StrictMode>,
);
