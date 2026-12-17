import type { RouteLeg, RouteLegRequest, RouteSegment } from "../../api/client";
import type { LatLng, TripPlan } from "../types";
import { stopKey } from "./tripRoute";

// 純函式：把行程拆成「出發地→站1→站2…」的各段請求，並檢查後端回傳的路線

/** 後端每次最多收 10 段 */
export const MAX_LEGS_PER_REQUEST = 10;

/** 行程中的一段：從哪裡到哪一站（toKey 是抵達那一站的 stopKey） */
export interface PlannedLeg {
  day: 1 | 2;
  toKey: string;
  from: LatLng;
  to: LatLng;
  departure_time: string | null;
  arrival_time: string | null;
}

const rfc3339 = (date: string, hhmm: string) => `${date}T${hhmm}:00+08:00`;

/**
 * 每天各自從出發地開始（沒有出發地就從第 1 站開始，第 1 站不產生路段）。
 * 時間只給第 1 天且知道日期時：從出發地出發的那一段（僅大眾運輸）指定抵達時間＝第 1 站開始時間，
 * 其餘段指定出發時間＝上一站結束時間；第 2 天沒有日期可靠，一律不給時間。
 */
export function planLegs(plan: TripPlan): PlannedLeg[] {
  const legs: PlannedLeg[] = [];
  const origin = plan.start.location;
  for (const day of [1, 2] as const) {
    const stops = plan.stops.filter((s) => s.day === day);
    const timed = day === 1 && plan.date !== null;
    stops.forEach((stop, i) => {
      const to = { lat: stop.lat, lng: stop.lng };
      let from: LatLng | null = null;
      let departure: string | null = null;
      let arrival: string | null = null;
      if (i === 0) {
        from = origin;
        if (timed && plan.mode === "transit") arrival = rfc3339(plan.date!, stop.start);
      } else {
        const prev = stops[i - 1];
        from = { lat: prev.lat, lng: prev.lng };
        if (timed) departure = rfc3339(plan.date!, prev.end);
      }
      if (!from) return;
      legs.push({
        day,
        toKey: stopKey(stop),
        from,
        to,
        departure_time: departure,
        arrival_time: arrival,
      });
    });
  }
  return legs;
}

export const toRequestLeg = (l: PlannedLeg): RouteLegRequest => ({
  origin: [l.from.lat, l.from.lng],
  destination: [l.to.lat, l.to.lng],
  departure_time: l.departure_time,
  arrival_time: l.arrival_time,
});

export function chunk<T>(items: T[], size = MAX_LEGS_PER_REQUEST): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const str = (v: unknown) => (typeof v === "string" && v ? v : null);
const KINDS: readonly RouteSegment["kind"][] = ["walk", "transit", "drive", "bicycle"];
const HEX = /^#[0-9a-fA-F]{6}$/;

function readPoint(v: unknown): [number, number] | null {
  if (!Array.isArray(v) || v.length < 2) return null;
  const [lat, lng] = v;
  if (typeof lat !== "number" || typeof lng !== "number") return null;
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  if (Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  return [lat, lng];
}

function readSegment(v: unknown): RouteSegment | null {
  if (!isObj(v)) return null;
  const kind = KINDS.find((k) => k === v.kind);
  if (!kind || !Array.isArray(v.path)) return null;
  const path = v.path.map(readPoint).filter((p): p is [number, number] => p !== null);
  if (path.length < 2) return null; // 少於兩點畫不出線
  const color = typeof v.color === "string" && HEX.test(v.color) ? v.color : null;
  return {
    kind,
    path,
    label: str(v.label),
    vehicle: str(v.vehicle),
    color,
    from_stop: str(v.from_stop),
    to_stop: str(v.to_stop),
  };
}

function readLeg(v: unknown): RouteLeg | null {
  if (!isObj(v) || !Array.isArray(v.segments)) return null;
  const segments = v.segments.map(readSegment).filter((s): s is RouteSegment => s !== null);
  if (segments.length === 0) return null;
  const n = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
  return { minutes: n(v.minutes), distance_m: n(v.distance_m), segments };
}

/** 回應的 legs 逐段檢查；長度對齊請求，壞掉或缺少的段落為 null（前端改畫直線） */
export function readRouteLegs(legs: unknown, expected: number): (RouteLeg | null)[] {
  const arr = Array.isArray(legs) ? legs : [];
  return Array.from({ length: expected }, (_, i) => readLeg(arr[i]));
}

/** 線上所有點（lat/lng），給地圖框視角用 */
export function pathPoints(legs: (RouteLeg | null)[]): LatLng[] {
  return legs.flatMap((l) =>
    l ? l.segments.flatMap((s) => s.path.map(([lat, lng]) => ({ lat, lng }))) : [],
  );
}

/** 折線上「走了一半長度」的點（平面近似即可），用來放路線標籤 */
export function pathMidpoint(path: [number, number][]): LatLng {
  const k = Math.cos((path[0][0] * Math.PI) / 180);
  const d = (a: [number, number], b: [number, number]) =>
    Math.hypot(b[0] - a[0], (b[1] - a[1]) * k);
  let total = 0;
  for (let i = 1; i < path.length; i++) total += d(path[i - 1], path[i]);
  let acc = 0;
  for (let i = 1; i < path.length; i++) {
    const seg = d(path[i - 1], path[i]);
    if (seg > 0 && acc + seg >= total / 2) {
      const f = (total / 2 - acc) / seg;
      return {
        lat: path[i - 1][0] + (path[i][0] - path[i - 1][0]) * f,
        lng: path[i - 1][1] + (path[i][1] - path[i - 1][1]) * f,
      };
    }
    acc += seg;
  }
  const [lat, lng] = path[Math.floor(path.length / 2)];
  return { lat, lng };
}
