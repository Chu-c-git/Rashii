import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { planKey, readTripPlan } from "./lib/tripRoute";
import type { TripPlan } from "./types";

/** 是否為物件（agent.state 在串流中可能是任何形狀） */
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;

/**
 * 行程卡的資料：
 * - live：目前 agent state 裡的行程（給地圖用；被新一輪估價或排程清掉後為 null）
 * - cards：以訊息 id 為鍵的行程快照。行程排好、該輪結束時，釘在當時最後一則助理訊息上，
 *   之後繼續聊天或 state 被取代，舊卡片都還在、還能用（做法同 sentPhotos）
 */
export function useTripCards(state: unknown, lastAssistantId: string | null, running: boolean) {
  const result = isObj(state) ? state.schedule_result : null;
  const next = readTripPlan(result);
  const nextKey = planKey(next);
  // state 每次 snapshot 都是新物件，內容沒變就回傳同一個，下游的 memo 才有用
  const stable = useRef<{ key: string | null; plan: TripPlan | null }>({ key: null, plan: null });
  if (stable.current.key !== nextKey) stable.current = { key: nextKey, plan: next };
  const live = stable.current.plan;

  const [cards, setCards] = useState<Record<string, TripPlan>>({});
  const attached = useRef<string | null>(null);

  useEffect(() => {
    // 行程被清掉（重排、改估價）：之後再排出一模一樣的行程，也要能產生新卡片
    if (!nextKey) attached.current = null;
  }, [nextKey]);

  useEffect(() => {
    if (running || !live || !nextKey || !lastAssistantId || attached.current === nextKey) return;
    attached.current = nextKey;
    setCards((prev) => ({ ...prev, [lastAssistantId]: live }));
  }, [running, live, nextKey, lastAssistantId]);

  const reset = useCallback(() => {
    setCards({});
    attached.current = null;
  }, []);

  return useMemo(() => ({ live, cards, reset }), [live, cards, reset]);
}
