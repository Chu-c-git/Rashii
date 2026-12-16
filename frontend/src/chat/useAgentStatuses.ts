import { useEffect, useRef, useState } from "react";
import { AGENT_ORDER, agentOfStep } from "./lib/agentLabels";
import type { StepEntry } from "./types";

export type AgentStatus = "idle" | "busy" | "done" | "error";

/** 角色列的順序：同總控流程，不含 chat */
export const RAIL_AGENTS = AGENT_ORDER.filter((key) => key !== "chat");

/** 財務與行程可能平行，開始／結束事件會來回切換；結束後至少再維持忙碌這麼久，避免動畫閃動 */
export const BUSY_LINGER_MS = 1000;

/** 由節點記錄算出每個 agent 的狀態：執行中或剛結束（linger 內）為 busy，否則看本次是否做完或出錯 */
export function computeAgentStatuses(
  steps: StepEntry[],
  now: number,
  lingerMs = BUSY_LINGER_MS,
): Record<string, AgentStatus> {
  const result: Record<string, AgentStatus> = {};
  for (const key of RAIL_AGENTS) result[key] = "idle";
  const rank: Record<AgentStatus, number> = { idle: 0, done: 1, error: 2, busy: 3 };
  for (const step of steps) {
    const key = agentOfStep(step.stepName)?.key;
    if (!key || !(key in result)) continue;
    let status: AgentStatus;
    if (step.status === "running") status = "busy";
    else if (now - (step.endedAt ?? step.startedAt) < lingerMs) status = "busy";
    else status = step.status === "error" ? "error" : "done";
    if (rank[status] > rank[result[key]]) result[key] = status;
  }
  return result;
}

/** 角色列用的狀態 hook：只看本次 run 的節點；steps 清空（新對話）時立刻全部回閒置 */
export function useAgentStatuses(steps: StepEntry[], running: boolean) {
  const [now, setNow] = useState(() => Date.now());
  const [runStart, setRunStart] = useState(0);
  const wasRunning = useRef(false);

  // 新的一次 run 開始時記下時間，之前的完成記號不再算「本次」
  useEffect(() => {
    if (running && !wasRunning.current) setRunStart(Date.now() - 300);
    wasRunning.current = running;
  }, [running]);

  const current = steps.filter((s) => s.startedAt >= runStart);

  // now 只會落後真實時間（偏向多顯示忙碌）；每次到期後 now 更新，會再排下一個到期點
  useEffect(() => {
    const t = Date.now();
    const ends = current.filter((s) => s.status !== "running" && s.endedAt).map((s) => s.endedAt!);
    const expiries = ends.map((at) => at + BUSY_LINGER_MS).filter((at) => at > t);
    if (expiries.length) {
      const timer = setTimeout(() => setNow(Date.now()), Math.min(...expiries) - t + 20);
      return () => clearTimeout(timer);
    }
    // 已無待到期項目：若 now 還停在舊值，補到現在，避免誤判仍在忙碌
    if (ends.length && now < Math.max(...ends) + BUSY_LINGER_MS) setNow(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [steps, runStart, now]);

  const statuses = computeAgentStatuses(current, now);
  const busyKeys = RAIL_AGENTS.filter((k) => statuses[k] === "busy");
  return { statuses, busyKeys };
}
