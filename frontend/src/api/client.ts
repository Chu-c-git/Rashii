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
