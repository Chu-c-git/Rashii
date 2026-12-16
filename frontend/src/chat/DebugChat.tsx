import { HttpAgent } from "@ag-ui/client";
import { CopilotKitProvider } from "@copilotkit/react-core/v2";
import { Plus, Send } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import AgentActivity from "./components/AgentActivity";
import DebugPanel from "./components/DebugPanel";
import ImageUpload from "./components/ImageUpload";
import StudioInputPicker from "./components/StudioInputPicker";
import type { AgentInfo, StudioInput } from "./types";
import { textOf, useChatSession } from "./useChatSession";
import "./chat.css";

/** 除錯版外層：取得 Agent 清單，替每個 id 建一個 HttpAgent 交給 CopilotKit（不需要 runtime） */
export default function DebugChat() {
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
      <DebugBody
        key={agentId}
        info={infos.find((i) => i.id === agentId)!}
        infos={infos}
        onSelectAgent={setAgentId}
      />
    </CopilotKitProvider>
  );
}

function DebugBody(props: {
  info: AgentInfo;
  infos: AgentInfo[];
  onSelectAgent: (id: string) => void;
}) {
  const { info, infos, onSelectAgent } = props;
  const {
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
    endRef,
    interruptElement,
    run,
    send,
    newThread,
  } = useChatSession(info.id);

  const pickInput = (input: StudioInput) => {
    setError("");
    agent.setState(input.input);
    // dev 圖直接吃 state 執行；chat 圖還需要使用者輸入訊息
    if (info.kind === "dev") void run();
  };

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
                  onClick={() => send()}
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
