import { Bell, ChevronDown, Compass, Menu } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { isDebugMode } from "../chat/lib/debugMode";
import type { View } from "./data";
import LandingView from "./views/LandingView";
import "./prototype.css";

// CopilotKit 體積大，只在進入聊天頁時才下載
const ChatView = lazy(() => import("../chat/ChatView"));

/**
 * 前端 prototype（複製自 https://rashii-rental-platfo-i9l7.bolt.host/）
 * 暫時版本：頁面切換用 state，不經過 router；資料都是 data.ts 的假資料。
 */
export default function PrototypeApp() {
  const [view, setView] = useState<View>(isDebugMode() ? "chat" : "landing");
  const [menuOpen, setMenuOpen] = useState(false);

  const navigate = (next: View) => {
    setView(next);
    setMenuOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const navButton = (target: View, label: string) => (
    <button
      className={view === target ? "nav-link active" : "nav-link"}
      onClick={() => navigate(target)}
    >
      {label}
    </button>
  );

  return (
    <div className="app-shell">
      <header className="site-header">
        <div className="nav-wrap">
          <button className="brand" onClick={() => navigate("landing")} aria-label="回到首頁">
            <span className="brand-mark">
              <Compass size={21} strokeWidth={2.5} />
            </span>
            <span>
              rashii<span className="brand-dot">.</span>
            </span>
          </button>
          <nav className={menuOpen ? "main-nav open" : "main-nav"}>
            {navButton("chat", "Agent 聊天室")}
            {navButton("landing", "關於 Rashii")}
          </nav>
          <div className="header-actions">
            <button className="icon-button notification" aria-label="通知">
              <Bell size={18} />
              <span />
            </button>
            <button className="profile-chip">
              <span className="avatar">林</span>
              <span className="profile-name">林同學</span>
              <ChevronDown size={15} />
            </button>
            <button
              className="menu-button"
              onClick={() => setMenuOpen(!menuOpen)}
              aria-label="開啟選單"
            >
              <Menu size={22} />
            </button>
          </div>
        </div>
      </header>

      {view === "chat" && (
        <Suspense fallback={<div className="chat-loading">載入聊天室…</div>}>
          <ChatView />
        </Suspense>
      )}
      {view === "landing" && <LandingView onStart={() => navigate("chat")} />}

      {view !== "chat" && (
        <footer className="site-footer">
          <div className="footer-brand">
            <span className="brand-mark">
              <Compass size={18} />
            </span>
            <b>rashii.</b>
            <span>讓租屋決定，更有依據。</span>
          </div>
          <div>© 2024 Rashii Project ｜ 資料僅供參考</div>
        </footer>
      )}
    </div>
  );
}
