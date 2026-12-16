import type {
  InterruptPayload,
  LandlordDraft,
  LatLng,
  MissingItem,
  TravelMode,
  TripPlan,
  TripStop,
} from "../types";

// 後端的 schedule_result / confirm 的 route / need_info 的 missing 都是串流中的 unknown，
// 一律用型別守衛讀取，格式不對的項目直接略過（寫法同 mapTarget.ts）

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const str = (v: unknown) => (typeof v === "string" && v ? v : null);
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const YMD = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
const MODES: readonly TravelMode[] = ["transit", "driving", "walking", "bicycling"];

export function readLatLng(v: unknown): LatLng | null {
  if (!Array.isArray(v) || v.length < 2) return null;
  const lat = num(v[0]);
  const lng = num(v[1]);
  if (lat === null || lng === null || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  return { lat, lng };
}

function readStop(v: unknown): TripStop | null {
  if (!isObj(v)) return null;
  const listingId = typeof v.listing_id === "string" ? v.listing_id : null;
  const lat = num(v.lat);
  const lng = num(v.lng);
  const start = typeof v.start === "string" && HHMM.test(v.start) ? v.start : null;
  const end = typeof v.end === "string" && HHMM.test(v.end) ? v.end : null;
  if (!listingId || lat === null || lng === null || !start || !end) return null;
  if (Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  return {
    day: v.day === 2 ? 2 : 1,
    listingId,
    title: str(v.title) ?? listingId,
    address: str(v.address),
    lat,
    lng,
    start,
    end,
  };
}

export function readStops(v: unknown): TripStop[] {
  if (!Array.isArray(v)) return [];
  return v.map(readStop).filter((s): s is TripStop => s !== null);
}

/** 後端在 schedule_result.status === "done" 且有排出站點時才回傳行程，否則 null */
export function readTripPlan(scheduleResult: unknown): TripPlan | null {
  if (!isObj(scheduleResult) || scheduleResult.status !== "done") return null;
  const stops = readStops(scheduleResult.itinerary);
  if (stops.length === 0) return null;
  const start = isObj(scheduleResult.start) ? scheduleResult.start : {};
  const date = typeof scheduleResult.date === "string" && YMD.test(scheduleResult.date);
  return {
    stops,
    start: { address: str(start.address), location: readLatLng(start.location) },
    date: date ? (scheduleResult.date as string) : null,
    mode: MODES.find((m) => m === scheduleResult.mode) ?? "transit",
  };
}

/** 待確認的 confirm payload 裡的推薦路線（還沒有出發地與日期資訊） */
export function readConfirmRoute(payload: InterruptPayload | null): TripPlan | null {
  if (!payload || payload.type !== "confirm") return null;
  const stops = readStops(payload.route);
  return stops.length
    ? { stops, start: { address: null, location: null }, date: null, mode: "transit" }
    : null;
}

/** 行程內容的指紋：內容一樣就視為同一趟，讓地圖與卡片不重複處理 */
export function planKey(plan: TripPlan | null): string | null {
  if (!plan) return null;
  const s = plan.start.location;
  return [
    plan.date ?? "",
    s ? `${s.lat},${s.lng}` : "",
    plan.stops.map((p) => `${p.day}:${p.listingId}@${p.start}-${p.end}`).join("|"),
  ].join("#");
}

export const stopKey = (s: Pick<TripStop, "day" | "listingId">) => `${s.day}:${s.listingId}`;

/** 缺漏欄位；格式不認得的項目略過，全部不認得就回傳 null（讓表單退回舊版） */
export function readMissing(v: unknown): MissingItem[] | null {
  if (!Array.isArray(v)) return null;
  const items: MissingItem[] = [];
  for (const m of v) {
    if (!isObj(m)) continue;
    const question = str(m.question) ?? "";
    if (
      m.scope === "constraints" &&
      (m.field === "start_address" || m.field === "available_time")
    ) {
      items.push({ scope: "constraints", field: m.field, question });
    } else if (
      m.scope === "candidate" &&
      typeof m.listing_id === "string" &&
      (m.field === "address" || m.field === "window")
    ) {
      items.push({
        scope: "candidate",
        listingId: m.listing_id,
        title: str(m.title) ?? m.listing_id,
        field: m.field,
        question,
      });
    }
  }
  return items.length ? items : null;
}

export function readLandlordDrafts(v: unknown): LandlordDraft[] {
  if (!Array.isArray(v)) return [];
  return v.flatMap((d) => {
    if (!isObj(d) || typeof d.text !== "string") return [];
    return [{ listingId: typeof d.listing_id === "string" ? d.listing_id : "", text: d.text }];
  });
}

/** 兩天用不同顏色；避開六角格的黃橘紅色階 */
export const dayColor = (day: number) => (day === 2 ? "#a21caf" : "#2563eb");

/** 所有要入鏡的點（站點加出發地） */
export function planPoints(plan: TripPlan): LatLng[] {
  const pts = plan.stops.map((s) => ({ lat: s.lat, lng: s.lng }));
  return plan.start.location ? [plan.start.location, ...pts] : pts;
}
