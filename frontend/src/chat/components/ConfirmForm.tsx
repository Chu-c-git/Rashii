import { Check, Copy } from "lucide-react";
import { useRef, useState } from "react";
import { readLandlordDrafts, readStops } from "../lib/tripRoute";
import type { InterruptFormProps, TripStop } from "../types";
import "./chat-components.css";

type Payload = Extract<InterruptFormProps["payload"], { type: "confirm" }>;

/** 複製文字；沒有剪貼簿權限（非 https、被瀏覽器擋）時回傳 false，由呼叫端改成手動選取 */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function DraftItem({ title, text }: { title: string; text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const preRef = useRef<HTMLPreElement>(null);

  async function copy() {
    if (await copyText(text)) {
      setState("copied");
      setTimeout(() => setState("idle"), 1800);
      return;
    }
    // 備援：把文字選起來，讓使用者自己按複製
    const el = preRef.current;
    if (el) {
      const range = document.createRange();
      range.selectNodeContents(el);
      const sel = window.getSelection();
      sel?.removeAllRanges();
      sel?.addRange(range);
    }
    setState("failed");
  }

  return (
    <div className="rc-draft">
      <div className="rc-draft-head">
        <strong>{title}</strong>
        <button type="button" className="rc-btn ghost sm" onClick={() => void copy()}>
          {state === "copied" ? <Check size={13} /> : <Copy size={13} />}
          {state === "copied" ? " 已複製" : " 複製"}
        </button>
      </div>
      <pre className="rc-pre" ref={preRef}>
        {text}
      </pre>
      {state === "failed" && (
        <div className="rc-warn">無法自動複製，文字已選取，請按 Ctrl+C 複製。</div>
      )}
    </div>
  );
}

/** 推薦行程的簡潔時間軸：每天一組，編號、時間、名稱 */
function RouteTimeline({ stops }: { stops: TripStop[] }) {
  const days = [...new Set(stops.map((s) => s.day))].sort();
  return (
    <div className="rc-route">
      {days.map((day) => (
        <div key={day}>
          {days.length > 1 && <div className="rc-route-day">第 {day} 天</div>}
          <ol>
            {stops
              .filter((s) => s.day === day)
              .map((s, i) => (
                <li key={s.listingId}>
                  <span className="rc-route-n">{i + 1}</span>
                  <span className="rc-route-time">
                    {s.start}–{s.end}
                  </span>
                  <span>{s.title}</span>
                </li>
              ))}
          </ol>
        </div>
      ))}
    </div>
  );
}

export default function ConfirmForm({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload;
  const rec = (p.recommendation ?? {}) as {
    summary?: string;
    cost?: { total_ntd?: number } | null;
    explanation?: unknown;
  };
  const stops = readStops(p.route);
  const drafts = readLandlordDrafts(p.landlord_drafts);
  const titles = new Map(stops.map((s) => [s.listingId, s.title]));
  const titleOf = (id: string) => titles.get(id) ?? id;
  const explanation = Array.isArray(rec.explanation)
    ? rec.explanation.filter((l): l is string => typeof l === "string")
    : [];

  // 房東回覆：可選的物件以路線上的站為主，其次是有草稿的物件
  const replyIds = [
    ...new Set([...stops.map((s) => s.listingId), ...drafts.map((d) => d.listingId)]),
  ].filter(Boolean);
  const [replyId, setReplyId] = useState(replyIds[0] ?? "");
  const [replyText, setReplyText] = useState("");

  return (
    <>
      {p.notice && <div className="rc-warn">{p.notice}</div>}
      <div className="rc-card">
        <strong>推薦方案</strong>
        {rec.summary && <div>{rec.summary}</div>}
        {stops.length > 0 && <RouteTimeline stops={stops} />}
        {rec.cost?.total_ntd != null && (
          <div className="rc-muted">總代價約 {rec.cost.total_ntd} 元</div>
        )}
        {explanation.map((line, i) => (
          <div className="rc-muted" key={i}>
            {line}
          </div>
        ))}
      </div>

      {drafts.length > 0 && (
        <details className="rc-drafts">
          <summary>給房東的訊息草稿（{drafts.length}）</summary>
          <div className="rc-muted">這些只是草稿，Rashii 不會代為傳送；請複製後自行聯絡房東。</div>
          {drafts.map((d, i) => (
            <DraftItem key={i} title={d.listingId ? titleOf(d.listingId) : "草稿"} text={d.text} />
          ))}
        </details>
      )}

      {replyIds.length > 0 && (
        <details className="rc-drafts">
          <summary>房東回覆了？貼上他的回覆</summary>
          <div className="rc-muted">Rashii 會看懂回覆的時間，並重新排行程。</div>
          <select
            className="rc-select"
            aria-label="哪一間的房東回覆"
            value={replyId}
            onChange={(e) => setReplyId(e.target.value)}
          >
            {replyIds.map((id) => (
              <option key={id} value={id}>
                {titleOf(id)}
              </option>
            ))}
          </select>
          <textarea
            className="rc-textarea rc-reply"
            aria-label="房東的回覆"
            placeholder="例：改三點半可以嗎？"
            value={replyText}
            onChange={(e) => setReplyText(e.target.value)}
          />
          <div className="rc-actions">
            <button
              type="button"
              className="rc-btn ghost sm"
              disabled={disabled || !replyId || !replyText.trim()}
              onClick={() =>
                onResolve({ landlord_reply: { listing_id: replyId, text: replyText.trim() } })
              }
            >
              送出回覆並重新規劃
            </button>
          </div>
        </details>
      )}

      <div className="rc-actions">
        <button
          className="rc-btn accent"
          disabled={disabled}
          onClick={() => onResolve({ choice: "recommended" })}
        >
          採用推薦
        </button>
        {p.alternatives.map((a) => (
          <button
            key={a.kind}
            className="rc-btn ghost"
            disabled={disabled}
            title={a.summary}
            onClick={() => onResolve({ choice: a.kind })}
          >
            {a.summary}（{a.total_ntd} 元）
          </button>
        ))}
        <button
          className="rc-btn ghost"
          disabled={disabled}
          onClick={() => onResolve({ cancel: true })}
        >
          取消
        </button>
      </div>
    </>
  );
}
