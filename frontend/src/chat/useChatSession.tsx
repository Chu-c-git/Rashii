import type { Interrupt } from "@ag-ui/client";
import { useAgent, useCopilotKit, useInterrupt } from "@copilotkit/react-core/v2";
import { useEffect, useRef, useState } from "react";
import InterruptForm from "./components/InterruptForm";
import type { InterruptPayload, PhotoDataUrl } from "./types";
import { useAgentRun } from "./useAgentRun";

/** 訊息內容可能是字串或多段內容，只取文字 */
export function textOf(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.map((part) => (part?.type === "text" ? part.text : "")).join("");
}

/** interrupt 內容：標準 interrupt 取 metadata.langgraph.raw（reason 只是顯示文字）；legacy 事件的 value 是 JSON 字串 */
function interruptPayload(
  interrupt: Interrupt | null,
  legacyValue: unknown,
): InterruptPayload | null {
  const raw = interrupt ? (interrupt.metadata?.langgraph as { raw?: unknown })?.raw : legacyValue;
  if (typeof raw !== "string") return (raw as InterruptPayload) ?? null;
  try {
    return JSON.parse(raw) as InterruptPayload;
  } catch {
    return null;
  }
}

/** 掛在 interrupt 表單旁，把待回答的 payload 回報給 hook（例如地圖要畫推薦路線）；interrupt 結束時清掉 */
function ReportPayload({
  payload,
  onChange,
}: {
  payload: InterruptPayload;
  onChange: (p: InterruptPayload | null) => void;
}) {
  // 舊版事件的 payload 每次 render 都是新物件，用內容當依賴才不會無限更新
  const key = JSON.stringify(payload);
  useEffect(() => {
    onChange(payload);
    return () => onChange(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return null;
}

/** reporter 會 append 一則 JSON 字串的 AIMessage（給程式讀），不顯示；除錯面板看得到 */
function isJsonObject(text: string): boolean {
  try {
    return /^[{[]/.test(text.trim()) && !!JSON.parse(text);
  } catch {
    return false;
  }
}

/** send 的覆寫參數：示範對話等程式端送出時直接帶入，不經過輸入框 */
export interface SendOverride {
  text?: string;
  photos?: PhotoDataUrl[];
  /** 併入 agent state 的欄位（例如示範案例的地址與開價，後端不從文字解析這兩項） */
  state?: Record<string, unknown>;
}

/** 只附照片沒打字時送出的預設文字 */
export const DEFAULT_PHOTO_TEXT = "請幫我評估這間房子。";

/** 一般版與除錯版共用的對話邏輯：訊息、送出、interrupt、執行、開新對話 */
export function useChatSession(agentId: string) {
  const { agent } = useAgent({ agentId });
  const { copilotkit } = useCopilotKit();
  const { steps, events, clearEvents, clearAll } = useAgentRun(agent);
  const [text, setText] = useState("");
  const [photos, setPhotos] = useState<PhotoDataUrl[]>([]);
  const [error, setError] = useState("");
  // 照片走 agent state 不在訊息內容裡，這裡記下每則訊息送出時附的照片，讓對話中看得到
  const [sentPhotos, setSentPhotos] = useState<Record<string, PhotoDataUrl[]>>({});
  // 目前等待回答的 interrupt 內容（沒有就 null）
  const [pendingPayload, setPendingPayload] = useState<InterruptPayload | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const running = agent.isRunning;

  // 大括號不可省：新版瀏覽器的 scrollIntoView 會回傳 Promise，被 React 當成 cleanup 會整頁崩潰
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [agent.messages, running]);

  const run = () =>
    copilotkit.runAgent({ agent }).catch((e: Error) => setError(`執行失敗：${e.message}`));

  const interruptElement = useInterrupt({
    agentId,
    renderInChat: false,
    render: ({ event, interrupt, resolve }) => {
      const payload = interruptPayload(interrupt, event.value);
      return payload ? (
        <>
          <ReportPayload payload={payload} onChange={setPendingPayload} />
          <InterruptForm
            payload={payload}
            disabled={running}
            onResolve={(answer) => {
              setError("");
              resolve(answer).catch((e: Error) => setError(`執行失敗：${e.message}`));
            }}
          />
        </>
      ) : (
        <pre className="chat-error">無法解析 interrupt 內容：{JSON.stringify(event.value)}</pre>
      );
    },
  });

  /** 不帶參數時送出輸入框的文字與照片；帶 override 時只送指定內容，輸入框保持原樣 */
  const send = (override?: SendOverride) => {
    const pics = override?.photos ?? (override ? [] : photos);
    const content = (override?.text ?? text).trim() || (pics.length ? DEFAULT_PHOTO_TEXT : "");
    if (!content || running) return;
    setError("");
    // 照片放進 state.photos；chat_new_photos 告訴 chat_input 這次要重新分析（否則視為追問）
    if (pics.length || override?.state) {
      agent.setState({
        ...agent.state,
        ...override?.state,
        ...(pics.length ? { photos: pics, chat_new_photos: true } : {}),
      });
    }
    const id = crypto.randomUUID();
    if (pics.length) setSentPhotos((prev) => ({ ...prev, [id]: pics }));
    agent.addMessage({ id, role: "user", content });
    if (!override) {
      setText("");
      setPhotos([]);
    }
    void run();
  };

  const newThread = () => {
    agent.abortRun();
    agent.threadId = crypto.randomUUID();
    agent.setMessages([]);
    agent.setState({});
    clearAll();
    setError("");
    setSentPhotos({});
  };

  const messages = agent.messages.filter(
    (m) =>
      (m.role === "user" || m.role === "assistant") &&
      !(m.role === "assistant" && isJsonObject(textOf(m.content))),
  );

  return {
    agent,
    messages,
    steps,
    events,
    clearEvents,
    running,
    error,
    setError,
    text,
    setText,
    photos,
    setPhotos,
    sentPhotos,
    pendingPayload,
    endRef,
    interruptElement,
    run,
    send,
    newThread,
  };
}
