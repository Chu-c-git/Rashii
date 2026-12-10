// 節點名稱 → 所屬 agent 的對照（活動時間軸分組用）

export interface AgentLabel {
  key: string;
  label: string;
  color: string;
}

const AGENTS: Record<string, AgentLabel> = {
  chat: { key: "chat", label: "聊天", color: "#9aa39c" },
  dispatcher: { key: "dispatcher", label: "任務分派", color: "#d06f3f" },
  spatial: { key: "spatial", label: "空間鑑識", color: "#355e5c" },
  market: { key: "market", label: "市場分析", color: "#4f7cac" },
  critic: { key: "critic", label: "Critic", color: "#8a5a9e" },
  finance: { key: "finance", label: "財務精算", color: "#b8913a" },
  scheduler: { key: "scheduler", label: "行程管家", color: "#4c8a5e" },
  report: { key: "report", label: "報告彙整", color: "#a04a4a" },
};

/** 由上到下的顯示順序（同總控流程） */
export const AGENT_ORDER = [
  "chat",
  "dispatcher",
  "spatial",
  "market",
  "critic",
  "finance",
  "scheduler",
  "report",
];

const AGENT_OF_NODE: Record<string, string> = {
  chat_input: "chat",
  chat_reply: "chat",
  rashii: "chat",
  dispatcher: "dispatcher",
  estimate: "spatial",
  spatial: "spatial",
  market: "market",
  intake: "market",
  parse_feedback: "market",
  query_comparables: "market",
  relax_criteria: "market",
  mark_insufficient: "market",
  adjust_and_price: "market",
  analyze_alternatives: "market",
  respond: "market",
  critic: "critic",
  finance: "finance",
  scheduler: "scheduler",
  validate: "scheduler",
  interpret: "scheduler",
  enrich: "scheduler",
  understand: "scheduler",
  ask_user: "scheduler",
  plan: "scheduler",
  negotiate: "scheduler",
  recommend: "scheduler",
  confirm: "scheduler",
  finalize: "scheduler",
  report: "report",
};

/** 節點名稱對應的 agent；未知節點回傳 null（呼叫端顯示原名） */
export function agentOfStep(stepName: string): AgentLabel | null {
  const key = AGENT_OF_NODE[stepName];
  return key ? AGENTS[key] : null;
}
