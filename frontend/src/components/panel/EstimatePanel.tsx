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

      {/*
        TODO(練習 5)：估價表單
        - 地址輸入 + 照片上傳（<input type="file" accept="image/*" capture="environment" multiple>）
        - 送出後呼叫 streamEstimate，逐步顯示每個 Agent 的進度與 Critic 退回原因
        - 結果顯示租金區間、推理依據，並標示「僅供參考，不具鑑價效力」（報告第七節）
      */}
    </div>
  );
}
