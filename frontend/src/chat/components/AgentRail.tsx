import { AlertTriangle, Check } from "lucide-react";
import { useState } from "react";
import { agentByKey, userLabel } from "../lib/agentLabels";
import { RAIL_AGENTS, type AgentStatus } from "../useAgentStatuses";
import "./agent-rail.css";

// 兩張圖都預先渲染（疊在一起、用 opacity 切換），換圖時才不會閃一下
const SPRITES = import.meta.glob("../../assets/agents/*.webp", {
  eager: true,
  query: "?url",
  import: "default",
}) as Record<string, string>;

function sprite(key: string, pose: "idle" | "busy") {
  return SPRITES[`../../assets/agents/${key}-${pose}.webp`];
}

const STATUS_TEXT: Record<AgentStatus, string> = {
  idle: "閒置",
  busy: "作業中",
  done: "已完成",
  error: "發生問題",
};

interface Tip {
  key: string;
  x: number;
  y: number;
  mobile: boolean;
}

interface Props {
  statuses: Record<string, AgentStatus>;
}

/** 七位 Agent 角色：閒置呼吸、作業中彈跳＋光暈，hover／focus 顯示名稱與狀態 */
export default function AgentRail({ statuses }: Props) {
  const [tip, setTip] = useState<Tip | null>(null);

  // 提示用 fixed 定位：捲動容器的 overflow 不會把它裁掉
  const show = (key: string, el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    const mobile = window.innerWidth <= 820;
    setTip(
      mobile
        ? {
            key,
            mobile,
            x: Math.min(Math.max(r.left + r.width / 2, 60), window.innerWidth - 60),
            y: r.bottom + 6,
          }
        : { key, mobile, x: r.right + 8, y: r.top + r.height / 2 },
    );
  };

  return (
    <>
      <ul className="ar-rail" aria-label="Agent 狀態">
        {RAIL_AGENTS.map((key, i) => {
          const agent = agentByKey(key);
          const status = statuses[key] ?? "idle";
          const name = userLabel(agent);
          return (
            <li
              key={key}
              className={`ar-item ${status}`}
              style={{ "--ar-color": agent.color, "--ar-delay": `${-i * 0.7}s` } as object}
              tabIndex={0}
              aria-label={`${name}，${STATUS_TEXT[status]}`}
              onMouseEnter={(e) => show(key, e.currentTarget)}
              onFocus={(e) => show(key, e.currentTarget)}
              onMouseLeave={() => setTip(null)}
              onBlur={() => setTip(null)}
            >
              <span className="ar-ring" aria-hidden />
              <span className="ar-sprite" aria-hidden>
                <img className="ar-img idle" src={sprite(key, "idle")} alt="" draggable={false} />
                <img className="ar-img busy" src={sprite(key, "busy")} alt="" draggable={false} />
              </span>
              {status === "done" && (
                <span className="ar-badge done" aria-hidden>
                  <Check size={10} strokeWidth={3.5} />
                </span>
              )}
              {status === "error" && (
                <span className="ar-badge error" aria-hidden>
                  <AlertTriangle size={10} strokeWidth={3} />
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {tip && (
        <div
          className={tip.mobile ? "ar-tip below" : "ar-tip"}
          style={{ left: tip.x, top: tip.y }}
          role="tooltip"
        >
          <b>{userLabel(agentByKey(tip.key))}</b>
          <span>{STATUS_TEXT[statuses[tip.key] ?? "idle"]}</span>
        </div>
      )}
    </>
  );
}
