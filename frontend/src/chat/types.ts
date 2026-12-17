// 聊天測試頁的共用型別（前端骨架與元件共用的介面約定，改動前請先對齊）

/** GET /api/agui/agents 的每一筆：可以對話或測試的圖 */
export interface AgentInfo {
  /** 圖名稱，同 langgraph.json，例如 rashii、2_market；AG-UI 端點為 /api/agui/{id} */
  id: string;
  /** 顯示名稱，例如「Rashii 總控（聊天）」 */
  label: string;
  description: string;
  /** chat：吃對話訊息的聊天外殼圖；dev：單一 Agent 子圖，用測試輸入（state）執行 */
  kind: "chat" | "dev";
}

/** GET /api/agui/studio-inputs?graph={id} 的每一筆：backend/studio_inputs 的情境檔 */
export interface StudioInput {
  /** 檔名（不含 .json），例如 normal_nccu_suite */
  name: string;
  graph: string;
  description: string;
  issues: string[];
  /** 直接當成 agent state 送出的輸入 */
  input: Record<string, unknown>;
  /** 遇到 interrupt 時依序回答的內容（選填） */
  resume: unknown[];
  /** true：input 裡還有 @photo 標記（沒有 _build 版本），照片不會真的送出 */
  has_photo_markers: boolean;
}

/** 活動時間軸的一筆：一個圖節點的執行（來自 AG-UI STEP_STARTED / STEP_FINISHED） */
export interface StepEntry {
  /** 前端產生的唯一 id */
  id: string;
  /** LangGraph 節點名稱，例如 dispatcher、query_comparables */
  stepName: string;
  status: "running" | "done" | "error";
  /** Date.now() 毫秒 */
  startedAt: number;
  endedAt?: number;
}

/** 除錯面板的原始事件記錄 */
export interface EventLogEntry {
  /** 前端產生的遞增序號 */
  seq: number;
  /** AG-UI 事件類型，例如 RUN_STARTED、STATE_SNAPSHOT */
  type: string;
  at: number;
  /** 原始事件內容 */
  payload: unknown;
}

/** 照片：已壓縮的 base64 data URL（image/jpeg），直接放進 state.photos */
export type PhotoDataUrl = string;

/** 後端 interrupt() 的內容；type 決定要顯示哪種表單 */
export type InterruptPayload =
  | {
      /** 任務分派：缺照片／地址／開價 */
      type: "need_input";
      reason: string;
      fields: ("photos" | "address" | "asking_rent_ntd")[];
    }
  | {
      /** 報告彙整：有可補齊的缺口 */
      type: "fill_gaps";
      questions: string[];
      gaps: { field: string; agent: string; question: string; key?: string }[];
      resume_format?: Record<string, string>;
    }
  | {
      /** 行程管家：排程資料不足 */
      type: "need_info";
      questions: unknown[];
      assumptions: unknown[];
      /** 結構化的缺漏欄位，與 questions 平行；舊後端沒有 */
      missing?: unknown[];
      /** 上一次的回答格式不對時的提醒 */
      notice?: string | null;
    }
  | {
      /** 行程管家：確認推薦行程 */
      type: "confirm";
      notice: string | null;
      recommendation: unknown;
      /** 推薦方案的逐站行程（含座標）；舊後端沒有 */
      route?: unknown;
      /** 出發地、看房日期、交通方式（與 schedule_result 同格式）；舊後端沒有 */
      start?: unknown;
      date?: unknown;
      mode?: unknown;
      alternatives: { kind: string; summary: string; total_ntd: number }[];
      landlord_drafts: unknown[];
      assumptions: unknown[];
      agent_messages: unknown[];
    };

/** 互動表單的 props：送出的 answer 會原封不動 resume 回後端 */
export interface InterruptFormProps {
  payload: InterruptPayload;
  onResolve: (answer: Record<string, unknown>) => void;
  /** 送出中，按鈕要停用 */
  disabled?: boolean;
}

/** 行程的一站（Taipei 當地時間；後端 itinerary / route 的每一筆，已通過型別檢查） */
export interface TripStop {
  day: 1 | 2;
  listingId: string;
  title: string;
  address: string | null;
  lat: number;
  lng: number;
  /** HH:MM */
  start: string;
  /** HH:MM */
  end: string;
}

export type TravelMode = "transit" | "driving" | "walking" | "bicycling";

export interface LatLng {
  lat: number;
  lng: number;
}

/** 一趟看房行程：站點、出發地、後端排定的日期與交通方式 */
export interface TripPlan {
  stops: TripStop[];
  start: { address: string | null; location: LatLng | null };
  /** YYYY-MM-DD；後端沒有指定時為 null */
  date: string | null;
  mode: TravelMode;
}

/** need_info 的一個缺漏項目：整體條件，或某間候選物件 */
export type MissingItem =
  | { scope: "constraints"; field: "start_address" | "available_time"; question: string }
  | {
      scope: "candidate";
      listingId: string;
      title: string;
      field: "address" | "window";
      question: string;
    };

/** 給房東的訊息草稿（只是草稿，Rashii 不會代送） */
export interface LandlordDraft {
  listingId: string;
  text: string;
}
