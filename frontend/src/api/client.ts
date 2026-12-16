// 之後可用 `npm run gen:api` 從後端 OpenAPI 自動產生型別（src/api/schema.d.ts），取代手寫型別

export async function getHealth(): Promise<{ status: string }> {
  const res = await fetch("/api/health");
  if (!res.ok) throw new Error(`health check failed: ${res.status}`);
  return res.json();
}

export type EstimateRequest = {
  address?: string;
  photos: string[];
};

export type AgentEvent = {
  event: string;
  data: unknown;
};

/**
 * TODO(練習 5)：消費後端的 SSE 串流。
 * - 原生 EventSource 只支援 GET；我們要 POST 照片，所以用 fetch + res.body.getReader()
 *   自己解析 `event:` / `data:` 行，或使用 @microsoft/fetch-event-source
 * - 每收到一個事件就呼叫 onEvent，讓 UI 顯示「空間鑑識中… → 市場分析中… → Critic 退回…」
 */
export async function streamEstimate(
  body: EstimateRequest,
  onEvent: (e: AgentEvent) => void,
): Promise<void> {
  void body;
  void onEvent;
  throw new Error("TODO(練習 5)");
}

// ---------- 歷史房源（比較案例）----------

export type ComparableItem = {
  id: string;
  source: "591" | "實價登錄";
  /** 591 為刊登價，實價登錄為成交價，兩者不可混稱 */
  price_kind: "刊登價" | "成交價";
  h3: string;
  lat: number;
  lng: number;
  room_type: string;
  building_type?: string | null;
  rent_ntd: number;
  area_ping?: number | null;
  floor?: number | null;
  /** ISO 日期字串 */
  date: string;
  date_precision: "day" | "month";
  distance_m: number;
};

export type ComparablesResponse = {
  center: [number, number];
  h3_resolution: number;
  items: ComparableItem[];
};

/** 查詢物件周邊的歷史房源；不傳 room_type，讓前端自行依房型篩選 */
export async function fetchComparables(
  lat: number,
  lng: number,
  signal?: AbortSignal,
  radiusM = 600,
  months = 24,
): Promise<ComparablesResponse> {
  const qs = new URLSearchParams({
    lat: String(lat),
    lng: String(lng),
    radius_m: String(radiusM),
    months: String(months),
  });
  const res = await fetch(`/api/comparables?${qs}`, { signal });
  if (!res.ok) throw new Error(`comparables failed: ${res.status}`);
  return res.json();
}
