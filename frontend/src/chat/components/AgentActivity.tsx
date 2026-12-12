import { useEffect, useState } from "react";
import type { StepEntry } from "../types";
import { AGENT_ORDER, agentOfStep } from "../lib/agentLabels";
import "./chat-components.css";

interface Props {
  steps: StepEntry[];
  running: boolean;
}

function seconds(ms: number) {
  return `${(ms / 1000).toFixed(1)} 秒`;
}

/** 依 agent 分組的活動時間軸，最上方顯示目前執行中的節點 */
export default function AgentActivity({ steps, running }: Props) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [running]);

  if (!running && steps.length === 0) {
    return <div className="rc-muted">尚無 Agent 活動。送出訊息後會在這裡顯示每個節點的進度。</div>;
  }

  // 未知節點歸入 "other"，其餘依 AGENT_ORDER 排序
  const groups = new Map<string, StepEntry[]>();
  for (const step of steps) {
    const key = agentOfStep(step.stepName)?.key ?? "other";
    groups.set(key, [...(groups.get(key) ?? []), step]);
  }
  const keys = [...AGENT_ORDER, "other"].filter((k) => groups.has(k));

  const current = [...steps].reverse().find((s) => s.status === "running");
  const currentAgent = current && agentOfStep(current.stepName);

  return (
    <div>
      <div className="rc-now">
        {current
          ? `目前：${currentAgent?.label ?? "未知"} · ${current.stepName}`
          : running
            ? "目前：等待中…"
            : "已完成"}
      </div>
      {keys.map((key) => {
        const list = groups.get(key)!;
        const meta = agentOfStep(list[0].stepName);
        return (
          <div className="rc-group" key={key} style={{ "--rc-color": meta?.color } as object}>
            <div className="rc-group-title">{meta?.label ?? "其他"}</div>
            {list.map((s) => (
              <div className={`rc-step ${s.status}`} key={s.id}>
                <span>{s.stepName}</span>
                <span>
                  {s.status === "running"
                    ? `執行中 ${seconds(now - s.startedAt)}`
                    : `${s.status === "error" ? "失敗 " : ""}${seconds((s.endedAt ?? s.startedAt) - s.startedAt)}`}
                </span>
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}
