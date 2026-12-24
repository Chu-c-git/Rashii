export type ApiStatus = "checking" | "ok" | "error";

const STATUS_TEXT: Record<ApiStatus, string> = {
  checking: "連線中…",
  ok: "後端已連線",
  error: "後端無法連線",
};

const STATUS_COLOR: Record<ApiStatus, string> = {
  checking: "bg-gray-400",
  ok: "bg-green-500",
  error: "bg-red-500",
};

/** 地圖測試頁（/ui_test）的面板：目前只顯示後端連線狀態；估價與對話在主畫面。 */
export default function EstimatePanel({ apiStatus }: { apiStatus: ApiStatus }) {
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-bold">Rashii</h1>
        <p className="text-sm text-gray-500">租金推理與動態排程 Agent</p>
      </header>

      <div className="flex items-center gap-2 text-sm">
        <span className={`h-2 w-2 rounded-full ${STATUS_COLOR[apiStatus]}`} />
        {STATUS_TEXT[apiStatus]}
      </div>
    </div>
  );
}
