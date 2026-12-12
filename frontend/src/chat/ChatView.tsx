import { HttpAgent, type Interrupt } from "@ag-ui/client";
import {
  CopilotKitProvider,
  useAgent,
  useCopilotKit,
  useInterrupt,
} from "@copilotkit/react-core/v2";
import { Plus, Send } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import AgentActivity from "./components/AgentActivity";
import DebugPanel from "./components/DebugPanel";
import ImageUpload from "./components/ImageUpload";
import InterruptForm from "./components/InterruptForm";
import StudioInputPicker from "./components/StudioInputPicker";
import type { AgentInfo, InterruptPayload, PhotoDataUrl, StudioInput } from "./types";
import { useAgentRun } from "./useAgentRun";
import "./chat.css";

/** 外層：取得 Agent 清單，替每個 id 建一個 HttpAgent 交給 CopilotKit（不需要 runtime） */
export default function ChatView() {
  const [infos, setInfos] = useState<AgentInfo[]>([]);
  const [error, setError] = useState("");
  const [agentId, setAgentId] = useState("");

  useEffect(() => {
    fetch("/api/agui/agents")
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((list: AgentInfo[]) => {
        setInfos(list);
        setAgentId(list[0]?.id ?? "");
      })
      .catch((e: Error) => setError(`無法取得 Agent 清單：${e.message}`));
  }, []);

  const agents = useMemo(
    () =>
      Object.fromEntries(
        infos.map((info) => [info.id, new HttpAgent({ url: `/api/agui/${info.id}` })]),
      ),
    [infos],
  );

  if (error) return <div className="chat-loading">{error}</div>;
  if (!agentId) return <div className="chat-loading">載入 Agent 清單…</div>;

  return (
    <CopilotKitProvider selfManagedAgents={agents}>
      {/* key：切換 Agent 時整個重建，thread / 事件記錄各自獨立 */}
      <ChatBody
        key={agentId}
        info={infos.find((i) => i.id === agentId)!}
        infos={infos}
        onSelectAgent={setAgentId}
      />
    </CopilotKitProvider>
  );
}

/** 訊息內容可能是字串或多段內容，只取文字 */
function textOf(content: unknown): string {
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

/** reporter 會 append 一則 JSON 字串的 AIMessage（給程式讀），不顯示；除錯面板看得到 */
function isJsonObject(text: string): boolean {
  try {
    return /^[{[]/.test(text.trim()) && !!JSON.parse(text);
  } catch {
    return false;
  }
}

function ChatBody(props: {
  info: AgentInfo;
  infos: AgentInfo[];
  onSelectAgent: (id: string) => void;
}) {
  const { info, infos, onSelectAgent } = props;
  const { agent } = useAgent({ agentId: info.id });
  const { copilotkit } = useCopilotKit();
  const { steps, events, clearEvents, clearAll } = useAgentRun(agent);
  const [text, setText] = useState("");
  const [photos, setPhotos] = useState<PhotoDataUrl[]>([]);
  const [error, setError] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const running = agent.isRunning;

  // 大括號不可省：新版瀏覽器的 scrollIntoView 會回傳 Promise，被 React 當成 cleanup 會整頁崩潰
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [agent.messages, running]);

  const run = () =>
    copilotkit.runAgent({ agent }).catch((e: Error) => setError(`執行失敗：${e.message}`));

  const interruptElement = useInterrupt({
    agentId: info.id,
    renderInChat: false,
    render: ({ event, interrupt, resolve }) => {
      const payload = interruptPayload(interrupt, event.value);
      return payload ? (
        <InterruptForm
          payload={payload}
          disabled={running}
          onResolve={(answer) => {
            setError("");
            resolve(answer).catch((e: Error) => setError(`執行失敗：${e.message}`));
          }}
        />
      ) : (
        <pre className="chat-error">無法解析 interrupt 內容：{JSON.stringify(event.value)}</pre>
      );
    },
  });

  const send = () => {
    const content = text.trim();
    if (!content || running) return;
    setError("");
    // 照片放進 state.photos；chat_new_photos 告訴 chat_input 這次要重新分析（否則視為追問）
    if (photos.length) agent.setState({ ...agent.state, photos, chat_new_photos: true });
    agent.addMessage({ id: crypto.randomUUID(), role: "user", content });
    setText("");
    setPhotos([]);
    void run();
  };

  const pickInput = (input: StudioInput) => {
    setError("");
    agent.setState(input.input);
    // dev 圖直接吃 state 執行；chat 圖還需要使用者輸入訊息
    if (info.kind === "dev") void run();
  };

  const newThread = () => {
    agent.abortRun();
    agent.threadId = crypto.randomUUID();
    agent.setMessages([]);
    agent.setState({});
    clearAll();
    setError("");
  };

  const messages = agent.messages.filter(
    (m) =>
      (m.role === "user" || m.role === "assistant") &&
      !(m.role === "assistant" && isJsonObject(textOf(m.content))),
  );

  return (
    <div className="chat-root">
      <div className="chat-toolbar">
        <select
          value={info.id}
          onChange={(e) => onSelectAgent(e.target.value)}
          title={info.description}
        >
          {infos.map((i) => (
            <option key={i.id} value={i.id}>
              {i.label}
            </option>
          ))}
        </select>
        <StudioInputPicker graph={info.id} onPick={pickInput} />
        <button className="chat-btn" onClick={newThread}>
          <Plus size={15} /> 新對話
        </button>
        <code className="chat-thread" title="thread_id">
          {agent.threadId}
        </code>
      </div>

      <div className="chat-main">
        <aside className="chat-side">
          <AgentActivity steps={steps} running={running} />
        </aside>

        <section className="chat-center">
          <div className="chat-messages">
            {messages.length === 0 && (
              <p className="chat-hint">
                {info.kind === "chat"
                  ? "上傳房間照片並描述需求（可貼 591 網址），例如：幫我估這間的合理租金。"
                  : "這是單一 Agent 子圖：從上方選一個測試輸入即可執行，結果請看右下除錯面板的 State。"}
              </p>
            )}
            {messages.map((m) => (
              <div key={m.id} className={`chat-msg ${m.role}`}>
                {m.role === "assistant" ? (
                  <ReactMarkdown>{textOf(m.content)}</ReactMarkdown>
                ) : (
                  textOf(m.content)
                )}
              </div>
            ))}
            {interruptElement}
            {error && <div className="chat-error">{error}</div>}
            <div ref={endRef} />
          </div>

          {info.kind === "chat" && (
            <div className="chat-composer">
              <ImageUpload photos={photos} onChange={setPhotos} disabled={running} />
              <div className="chat-input-row">
                <textarea
                  value={text}
                  rows={2}
                  placeholder="輸入訊息，Enter 送出（Shift+Enter 換行）"
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      send();
                    }
                  }}
                />
                <button
                  className="chat-btn primary"
                  disabled={running || !text.trim()}
                  onClick={send}
                >
                  <Send size={15} /> 送出
                </button>
              </div>
            </div>
          )}
        </section>
      </div>

      <div className="chat-debug">
        <DebugPanel
          threadId={agent.threadId}
          state={agent.state}
          events={events}
          onClear={clearEvents}
        />
      </div>
    </div>
  );
}
