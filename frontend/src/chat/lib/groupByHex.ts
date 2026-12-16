import type { ComparableItem } from "../../api/client";

export const ROOM_FILTERS = ["全部", "整層住家", "獨立套房", "分租套房", "雅房"] as const;
export type RoomFilter = (typeof ROOM_FILTERS)[number];

export interface HexCell {
  h3: string;
  count: number;
  /** 該格租金中位數（元/月） */
  medianRent: number;
  /** 由新到舊 */
  items: ComparableItem[];
}

export function median(values: number[]): number {
  if (values.length === 0) return 0;
  const s = [...values].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

/** 線性內插的百分位數（q 為 0–1） */
export function quantile(values: number[], q: number): number {
  if (values.length === 0) return 0;
  const s = [...values].sort((a, b) => a - b);
  const pos = (s.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}

/** ISO 日期字串前 10 碼可直接字串比較，不經 Date，避免時區位移 */
const byNewest = (a: ComparableItem, b: ComparableItem) =>
  b.date.slice(0, 10).localeCompare(a.date.slice(0, 10));

/** 依房型篩選後，把案例按 H3 格子分組並算中位數；純函式，可單獨測試 */
export function groupByHex(items: ComparableItem[], filter: RoomFilter = "全部"): HexCell[] {
  const groups = new Map<string, ComparableItem[]>();
  for (const it of items) {
    if (filter !== "全部" && it.room_type !== filter) continue;
    const g = groups.get(it.h3);
    if (g) g.push(it);
    else groups.set(it.h3, [it]);
  }
  return [...groups].map(([h3, list]) => ({
    h3,
    count: list.length,
    medianRent: median(list.map((i) => i.rent_ntd)),
    items: list.sort(byNewest),
  }));
}

/** 各房型的案例數，給篩選鈕顯示並判斷預設值是否有資料 */
export function countByRoomType(items: ComparableItem[]): Record<string, number> {
  const out: Record<string, number> = { 全部: items.length };
  for (const it of items) out[it.room_type] = (out[it.room_type] ?? 0) + 1;
  return out;
}

/** 色階範圍：取各格中位數的 p10–p90，免得極端值把顏色壓成一片；格子太少時退回全範圍 */
export function rentDomain(cells: HexCell[]): [number, number] {
  const v = cells.map((c) => c.medianRent);
  if (v.length === 0) return [0, 1];
  let [lo, hi] =
    v.length >= 5 ? [quantile(v, 0.1), quantile(v, 0.9)] : [Math.min(...v), Math.max(...v)];
  if (hi - lo < 1) {
    lo -= 500;
    hi += 500;
  }
  return [lo, hi];
}

/** 「2026 年 10 月」或「2026/10/03」；直接解析 ISO 字串，不轉時區 */
export function formatItemDate(date: string, precision: "day" | "month"): string {
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(date);
  if (!m) return date;
  if (precision === "month" || !m[3]) return `${m[1]} 年 ${Number(m[2])} 月`;
  return `${m[1]}/${m[2]}/${m[3]}`;
}
