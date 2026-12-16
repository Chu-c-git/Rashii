import { useRef } from "react";

/** 地圖要標示的目標物件；來自 agent state，欄位都可能缺漏 */
export interface MapTarget {
  lat: number;
  lng: number;
  roomType: string | null;
  rentNtd: number | null;
  address: string | null;
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const str = (v: unknown) => (typeof v === "string" && v ? v : null);
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** 串流中的 snapshot 可能只有部分欄位，所以一律當 unknown 防禦式讀取 */
export function readMapTarget(state: unknown): MapTarget | null {
  if (!isObj(state) || !Array.isArray(state.location) || state.location.length < 2) return null;
  const lat = num(state.location[0]);
  const lng = num(state.location[1]);
  if (lat === null || lng === null || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  const listing = isObj(state.listing) ? state.listing : {};
  return {
    lat,
    lng,
    roomType: str(listing.room_type),
    rentNtd: num(listing.rent_ntd),
    address: str(listing.address),
  };
}

/** 內容沒變就回傳同一個物件，讓下游的 memo 不因輸入框打字而重算 */
export function useMapTarget(state: unknown): MapTarget | null {
  const prev = useRef<MapTarget | null>(null);
  const next = readMapTarget(state);
  const p = prev.current;
  const same =
    p === next ||
    (p !== null &&
      next !== null &&
      p.lat === next.lat &&
      p.lng === next.lng &&
      p.roomType === next.roomType &&
      p.rentNtd === next.rentNtd &&
      p.address === next.address);
  if (!same) prev.current = next;
  return prev.current;
}
