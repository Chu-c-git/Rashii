import { useState } from "react";
import { ChevronDown, ChevronRight, Copy, Trash2 } from "lucide-react";
import type { EventLogEntry } from "../types";
import "./chat-components.css";

interface Props {
  threadId: string | null;
  state: unknown;
  events: EventLogEntry[];
  onClear: () => void;
}

/** 可收合的除錯面板：state JSON、AG-UI 原始事件、thread_id */
export default function DebugPanel({ threadId, state, events, onClear }: Props) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"state" | "events">("state");
  const [filter, setFilter] = useState("");

  const types = [...new Set(events.map((e) => e.type))].sort();
  const shown = filter ? events.filter((e) => e.type === filter) : events;

  return (
    <div className="rc-card">
      <div className="rc-debug-head" onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />} 除錯面板
        <span className="rc-muted">（{events.length} 筆事件）</span>
      </div>
      {open && (
        <>
          <div className="rc-tabs">
            <button
              className={`rc-tab${tab === "state" ? " active" : ""}`}
              onClick={() => setTab("state")}
            >
              State JSON
            </button>
            <button
              className={`rc-tab${tab === "events" ? " active" : ""}`}
              onClick={() => setTab("events")}
            >
              事件記錄
            </button>
            {tab === "events" && (
              <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">全部類型</option>
                {types.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            )}
            <button className="rc-btn ghost sm" onClick={onClear}>
              <Trash2 size={12} /> 清除
            </button>
          </div>
          <div className="rc-muted" style={{ marginBottom: 6 }}>
            thread_id：{threadId ?? "（尚未建立）"}{" "}
            {threadId && (
              <button
                className="rc-btn ghost sm"
                onClick={() => void navigator.clipboard.writeText(threadId)}
              >
                <Copy size={12} /> 複製
              </button>
            )}
          </div>
          {tab === "state" ? (
            <pre className="rc-pre">{JSON.stringify(state ?? {}, null, 2)}</pre>
          ) : (
            <div>
              {shown.map((e) => (
                <details className="rc-event" key={e.seq}>
                  <summary>
                    <span className="rc-muted">#{e.seq}</span>
                    <span>{e.type}</span>
                    <span className="rc-muted">{new Date(e.at).toLocaleTimeString()}</span>
                  </summary>
                  <pre className="rc-pre">{JSON.stringify(e.payload, null, 2)}</pre>
                </details>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
