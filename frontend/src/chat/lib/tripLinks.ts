import type { LatLng, TravelMode, TripPlan, TripStop } from "../types";

// 純函式：組 Google Maps 導航與 Google 日曆連結（不用 .ics、不接 OAuth）

const MAPS_DIR = "https://www.google.com/maps/dir/";
const CALENDAR = "https://calendar.google.com/calendar/render";

const point = (p: LatLng) => `${p.lat},${p.lng}`;
const stopPoint = (s: TripStop): LatLng => ({ lat: s.lat, lng: s.lng });

/** 台北時間的今天（YYYY-MM-DD），日期欄位的最小值；不受使用者電腦時區影響 */
export function taipeiToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei" }).format(now);
}

/** 591 物件頁；只有純數字的編號才有頁面 */
export function listing591Url(listingId: string): string | null {
  return /^\d+$/.test(listingId) ? `https://rent.591.com.tw/${listingId}` : null;
}

/**
 * 一站的出發點：每天第一站從出發地出發，其餘從上一站。
 * 大眾運輸不支援多個停靠點，所以每一段各給一個連結。
 * label 是給人看的名稱；origin 為 null 表示不知道出發地（導航時省略 origin，Google 會用目前位置）
 */
export interface Leg {
  stop: TripStop;
  /** 該日第幾站，從 1 起算 */
  index: number;
  origin: string | null;
  originLabel: string;
}

export function legsOfDay(plan: TripPlan, day: 1 | 2): Leg[] {
  const stops = plan.stops.filter((s) => s.day === day);
  const { address, location } = plan.start;
  return stops.map((stop, i) => {
    if (i > 0) {
      const prev = stops[i - 1];
      return { stop, index: i + 1, origin: point(stopPoint(prev)), originLabel: prev.title };
    }
    // 有座標用座標，只有地址就用地址，都沒有就省略
    return {
      stop,
      index: 1,
      origin: location ? point(location) : address,
      originLabel: address ?? (location ? point(location) : "目前位置"),
    };
  });
}

/** Google Maps 導航連結；目的地一律用座標 */
export function mapsDirUrl(leg: Leg, mode: TravelMode): string {
  const q = new URLSearchParams({ api: "1" });
  if (leg.origin) q.set("origin", leg.origin);
  q.set("destination", point(stopPoint(leg.stop)));
  q.set("travelmode", mode);
  return `${MAPS_DIR}?${q}`;
}

const compactDate = (ymd: string) => ymd.replaceAll("-", "");
const compactTime = (hhmm: string) => hhmm.replace(":", "") + "00";

/** Google 日曆「新增活動」連結；沒有看房日期就回傳 null */
export function calendarUrl(leg: Leg, plan: TripPlan, date: string | null): string | null {
  if (!date) return null;
  const { stop } = leg;
  const d = compactDate(date);
  const link591 = listing591Url(stop.listingId);
  const details = [
    `時間：${stop.start}–${stop.end}（第 ${stop.day} 天第 ${leg.index} 站）`,
    `從：${leg.originLabel}`,
    `導航：${mapsDirUrl(leg, plan.mode)}`,
    ...(link591 ? [`591：${link591}`] : []),
    "時間為 Rashii 建議，請先與房東確認",
  ].join("\n");
  const q = new URLSearchParams({
    action: "TEMPLATE",
    text: `看房：${stop.title}`,
    dates: `${d}T${compactTime(stop.start)}/${d}T${compactTime(stop.end)}`,
    ctz: "Asia/Taipei",
    location: stop.address ?? point(stopPoint(stop)),
    details,
  });
  return `${CALENDAR}?${q}`;
}
