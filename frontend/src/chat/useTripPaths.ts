import { useEffect, useMemo, useState } from "react";
import { fetchRoutes, type RouteLeg } from "../api/client";
import { chunk, planLegs, readRouteLegs, toRequestLeg, type PlannedLeg } from "./lib/tripPaths";
import { planKey } from "./lib/tripRoute";
import type { TripPlan } from "./types";

const CACHE_SIZE = 8;
/** 已查過的路線（planKey → 各段）；同一趟行程不重複打 Google */
const cache = new Map<string, (RouteLeg | null)[]>();

function remember(key: string, legs: (RouteLeg | null)[]) {
  cache.delete(key);
  cache.set(key, legs);
  if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value!);
}

export interface TripPaths {
  status: "idle" | "loading" | "done";
  /** 行程各段（出發地→站1→站2…）與對應的實際路線；null 代表沒有路線，要畫直線 */
  legs: { leg: PlannedLeg; route: RouteLeg | null }[];
}

/**
 * 查一趟行程的實際路線：同一份行程只查一次，換行程就中止舊請求並忽略過期的回應。
 * 單段或整批失敗都只是該段沒有路線（畫直線），不會讓地圖壞掉。
 */
export function useTripPaths(plan: TripPlan | null): TripPaths {
  const key = planKey(plan);
  const planned = useMemo(() => (plan ? planLegs(plan) : []), [plan]);
  const [state, setState] = useState<{ key: string; routes: (RouteLeg | null)[] } | null>(null);

  useEffect(() => {
    // 以 planKey 判斷是不是同一趟；plan 物件本身每次可能是新的，不放進依賴
    const p = plan;
    const legs = planned;
    if (!key || !p || legs.length === 0) return;
    const hit = cache.get(key);
    if (hit) {
      setState({ key, routes: hit });
      return;
    }
    const ctl = new AbortController();
    Promise.all(
      chunk(legs).map((part) =>
        fetchRoutes(p.mode, part.map(toRequestLeg), ctl.signal)
          .then((res) => readRouteLegs(res.legs, part.length))
          // 這一批失敗：整批沒有路線；被中止則往外丟
          .catch((e: Error) => {
            if (e.name === "AbortError") throw e;
            return part.map(() => null);
          }),
      ),
    )
      .then((parts) => {
        const routes = parts.flat();
        if (routes.some((r) => r !== null)) remember(key, routes);
        if (!ctl.signal.aborted) setState({ key, routes });
      })
      .catch(() => {});
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return useMemo(() => {
    if (!key || planned.length === 0) return { status: "idle", legs: [] };
    const ready = state?.key === key;
    return {
      status: ready ? "done" : "loading",
      legs: planned.map((leg, i) => ({ leg, route: ready ? (state.routes[i] ?? null) : null })),
    };
  }, [key, planned, state]);
}
