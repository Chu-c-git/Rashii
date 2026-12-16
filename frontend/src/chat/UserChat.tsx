import { Plus, Send } from "lucide-react";
import ReactMarkdown from "react-markdown";
import AgentRail from "./components/AgentRail";
import ImageUpload from "./components/ImageUpload";
import { agentByKey, userLabel } from "./lib/agentLabels";
import { textOf, useChatSession } from "./useChatSession";
import { useAgentStatuses } from "./useAgentStatuses";
import "./chat.css";
import "./user-chat.css";

/** 一般使用者版：左側角色列、中間對話、右側預留地圖（之後接上） */
export default function UserChat({ agentId }: { agentId: string }) {
  const {
    messages,
    steps,
    running,
    error,
    text,
    setText,
    photos,
    setPhotos,
    endRef,
    interruptElement,
    send,
    newThread,
  } = useChatSession(agentId);
  const { statuses, busyKeys } = useAgentStatuses(steps, running);

  // 等待使用者回覆 interrupt 時不顯示「作業中」
  const busyNames = busyKeys.map((k) => userLabel(agentByKey(k))).join("、") || "Rashii 總控";

  return (
    <div className="uc-root">
      <aside className="uc-rail">
        <AgentRail statuses={statuses} />
      </aside>

      <section className="uc-chat">
        <div className="uc-head">
          <span className="uc-title">Rashii 總控</span>
          <button className="chat-btn" onClick={newThread}>
            <Plus size={15} /> 新對話
          </button>
        </div>

        <div className="chat-messages">
          {messages.length === 0 && (
            <p className="chat-hint">
              上傳房間照片並描述需求（可貼 591 網址），例如：幫我估這間的合理租金。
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

        <div className="uc-thinking" aria-live="polite">
          {running && !interruptElement && `${busyNames} 作業中…`}
        </div>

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
      </section>

      {/* 地圖預留位置：之後在這裡放歷史房源地圖 */}
      <section className="uc-map" aria-label="周邊歷史房源地圖">
        <p>找房時，這裡會顯示周邊的歷史房源</p>
      </section>
    </div>
  );
}
