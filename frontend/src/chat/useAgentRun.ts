import type { AbstractAgent, AgentSubscriber } from "@ag-ui/client";
import { useEffect, useRef, useState } from "react";
import type { EventLogEntry, StepEntry } from "./types";

const MAX_EVENTS = 500;
const MAX_STRING = 200;

/** 長字串（照片 base64 等）在事件記錄中截斷，避免撐爆記憶體與畫面 */
function truncate(event: unknown): unknown {
  return JSON.parse(
    JSON.stringify(event, (_key, value) =>
      typeof value === "string" && value.length > MAX_STRING
        ? `${value.slice(0, 80)}…(${value.length} 字元)`
        : value,
    ),
  );
}

/** 訂閱 AG-UI 事件，整理成活動時間軸（steps）與除錯事件記錄（events） */
export function useAgentRun(agent: AbstractAgent) {
  const [steps, setSteps] = useState<StepEntry[]>([]);
  const [events, setEvents] = useState<EventLogEntry[]>([]);
  const seq = useRef(0);

  useEffect(() => {
    // 把仍在執行的節點收尾；有給 stepName 時只收最近一個同名節點
    const finishRunning = (status: "done" | "error", stepName?: string) =>
      setSteps((prev) => {
        const next = [...prev];
        for (let i = next.length - 1; i >= 0; i--) {
          if (next[i].status !== "running" || (stepName && next[i].stepName !== stepName)) continue;
          next[i] = { ...next[i], status, endedAt: Date.now() };
          if (stepName) break;
        }
        return next;
      });

    const subscriber: AgentSubscriber = {
      onEvent: ({ event }) =>
        setEvents((prev) =>
          [
            ...prev,
            {
              seq: ++seq.current,
              type: String(event.type),
              at: Date.now(),
              payload: truncate(event),
            },
          ].slice(-MAX_EVENTS),
        ),
      // 子圖的 snapshot 可能只含部分欄位：合併進目前 state，不整個覆蓋
      onStateSnapshotEvent: ({ event, state }) => ({ state: { ...state, ...event.snapshot } }),
      onStepStartedEvent: ({ event }) =>
        setSteps((prev) => [
          ...prev,
          {
            id: `${event.stepName}-${++seq.current}`,
            stepName: event.stepName,
            status: "running",
            startedAt: Date.now(),
          },
        ]),
      onStepFinishedEvent: ({ event }) => finishRunning("done", event.stepName),
      onRunFailed: () => finishRunning("error"),
      onRunFinalized: () => finishRunning("done"),
    };
    return agent.subscribe(subscriber).unsubscribe;
  }, [agent]);

  return {
    steps,
    events,
    clearEvents: () => setEvents([]),
    clearAll: () => {
      setSteps([]);
      setEvents([]);
    },
  };
}
