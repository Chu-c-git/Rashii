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

/**
 * 目前的地圖目標；內容沒變就回傳同一個物件，讓下游的 memo 不因輸入框打字而重算。
 * turnId：最後一則使用者訊息的 id。流程暫停等補資料時，外層圖會送出 location 為 null 的 snapshot
 * （子圖的結果還沒寫回外層），所以同一輪內出現過的目標不因 null 而清掉；換一輪或開新對話才清。
 */
export function useMapTarget(state: unknown, turnId: string | null): MapTarget | null {
  const prev = useRef<{ target: MapTarget | null; turnId: string | null }>({
    target: null,
    turnId: null,
  });
  const next = readMapTarget(state);
  const p = prev.current.target;
  if (next === null) {
    if (p !== null && prev.current.turnId !== turnId) prev.current = { target: null, turnId };
    return prev.current.target;
  }
  const same =
    p !== null &&
    p.lat === next.lat &&
    p.lng === next.lng &&
    p.roomType === next.roomType &&
    p.rentNtd === next.rentNtd &&
    p.address === next.address;
  // turnId 記的是目標「首次出現」的那一輪：新一輪開頭 state 還留著舊目標，不可算成這一輪的
  if (!same) prev.current = { target: next, turnId };
  return prev.current.target;
}
