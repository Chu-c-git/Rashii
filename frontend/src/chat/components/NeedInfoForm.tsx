import { useMemo, useState } from "react";
import { isDebugMode } from "../lib/debugMode";
import { readMissing } from "../lib/tripRoute";
import { taipeiToday } from "../lib/tripLinks";
import type { InterruptFormProps, MissingItem } from "../types";
import Field from "./FormField";
import "./chat-components.css";

type Payload = Extract<InterruptFormProps["payload"], { type: "need_info" }>;
type Pair = { from: string; until: string };
const EMPTY: Pair = { from: "", until: "" };

/** 時間區間的檢查：兩格都空是「沒填」，只填一格或起訖相反要提醒 */
function pairProblem(p: Pair): string | null {
  if (!p.from && !p.until) return null;
  if (!p.from || !p.until) return "起訖時間要成對填寫";
  return p.from < p.until ? null : "開始時間要早於結束時間";
}

function TimePair({
  label,
  value,
  onChange,
  hint,
}: {
  label: string;
  value: Pair;
  onChange: (p: Pair) => void;
  hint?: string;
}) {
  const problem = pairProblem(value);
  return (
    <div className="rc-field-group">
      <div className="rc-field">{label}</div>
      {hint && <div className="rc-muted">{hint}</div>}
      <div className="rc-pair">
        <input
          className="rc-input"
          type="time"
          aria-label={`${label}：開始`}
          value={value.from}
          onChange={(e) => onChange({ ...value, from: e.target.value })}
        />
        <span>–</span>
        <input
          className="rc-input"
          type="time"
          aria-label={`${label}：結束`}
          value={value.until}
          onChange={(e) => onChange({ ...value, until: e.target.value })}
        />
      </div>
      {problem && <div className="rc-warn">{problem}</div>}
    </div>
  );
}

/**
 * 行程管家資料不足：後端的 missing 逐項列出缺什麼，這裡就逐項給輸入框。
 * 沒有 missing（舊後端）或除錯版才顯示 JSON 備援；只送出使用者有填的欄位。
 */
export default function NeedInfoForm({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload;
  const missing = useMemo(() => readMissing(p.missing), [p.missing]);
  const showJson = missing === null || isDebugMode();
  const today = taipeiToday();

  const [startAddress, setStartAddress] = useState("");
  const [date, setDate] = useState("");
  const [avail, setAvail] = useState<Pair>(EMPTY);
  const [addresses, setAddresses] = useState<Record<string, string>>({});
  const [windows, setWindows] = useState<Record<string, Pair>>({});
  const [json, setJson] = useState("");
  const [jsonError, setJsonError] = useState("");

  const items: MissingItem[] = missing ?? [];
  const needStart = items.some((m) => m.scope === "constraints" && m.field === "start_address");
  const needAvail = items.some((m) => m.scope === "constraints" && m.field === "available_time");
  const candidates = items.filter((m) => m.scope === "candidate");

  // 逐項檢查：必填沒填、成對、先後、日期不可早於今天
  const problems: string[] = [];
  if (needStart && !startAddress.trim()) problems.push("請填出發地點");
  if (needAvail && (!avail.from || !avail.until)) problems.push("請填可以看房的時間");
  if (pairProblem(avail)) problems.push("可看房時間不正確");
  if (date && date < today) problems.push("看房日期不能早於今天");
  for (const m of candidates) {
    if (m.scope !== "candidate") continue;
    if (m.field === "address" && !(addresses[m.listingId] ?? "").trim())
      problems.push(`請填「${m.title}」的地址`);
    if (m.field === "window") {
      const w = windows[m.listingId] ?? EMPTY;
      if (!w.from || !w.until || pairProblem(w)) problems.push(`請填「${m.title}」的可看時段`);
    }
  }
  const canSubmit = missing === null || problems.length === 0;

  function submit() {
    const constraints: Record<string, unknown> = {};
    if (startAddress.trim()) constraints.start_address = startAddress.trim();
    if (date) constraints.date = date;
    if (avail.from && avail.until && !pairProblem(avail)) {
      constraints.available_from = avail.from;
      constraints.available_until = avail.until;
    }
    const cands: Record<string, Record<string, unknown>> = {};
    for (const m of candidates) {
      if (m.scope !== "candidate") continue;
      if (m.field === "address") {
        const a = (addresses[m.listingId] ?? "").trim();
        if (a) cands[m.listingId] = { ...cands[m.listingId], address: a };
      } else {
        const w = windows[m.listingId];
        if (w && w.from && w.until && !pairProblem(w))
          cands[m.listingId] = { ...cands[m.listingId], window: [w.from, w.until] };
      }
    }
    let extra: Record<string, unknown> = {};
    if (showJson && json.trim()) {
      try {
        extra = JSON.parse(json);
      } catch {
        setJsonError("JSON 格式錯誤");
        return;
      }
    }
    setJsonError("");
    onResolve({
      ...extra,
      candidates: { ...cands, ...((extra.candidates as object) ?? {}) },
      constraints: { ...constraints, ...((extra.constraints as object) ?? {}) },
    });
  }

  return (
    <>
      {p.notice && <div className="rc-warn">{p.notice}</div>}
      {missing === null ? (
        <ul>
          {p.questions.map((q, i) => (
            <li key={i}>{typeof q === "string" ? q : JSON.stringify(q)}</li>
          ))}
        </ul>
      ) : (
        <div>還需要幾項資料才能排行程：</div>
      )}
      {p.assumptions.length > 0 && (
        <div className="rc-muted">
          目前的假設：
          {p.assumptions.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join("；")}
        </div>
      )}

      {candidates.map((m) =>
        m.scope !== "candidate" ? null : m.field === "address" ? (
          <Field key={`${m.listingId}-a`} label={`「${m.title}」的地址`}>
            <input
              className="rc-input"
              value={addresses[m.listingId] ?? ""}
              placeholder="例：臺北市文山區指南路二段64號"
              onChange={(e) => setAddresses({ ...addresses, [m.listingId]: e.target.value })}
            />
          </Field>
        ) : (
          <TimePair
            key={`${m.listingId}-w`}
            label={`「${m.title}」的可看時段`}
            hint="房東方便讓你看房的時間"
            value={windows[m.listingId] ?? EMPTY}
            onChange={(w) => setWindows({ ...windows, [m.listingId]: w })}
          />
        ),
      )}

      <Field label={needStart ? "出發地點（必填）" : "出發地點（選填）"}>
        <input
          className="rc-input"
          value={startAddress}
          placeholder="地址或地標，例：政治大學"
          onChange={(e) => setStartAddress(e.target.value)}
        />
      </Field>
      <Field label="看房日期（建議填寫）">
        <input
          className="rc-input"
          type="date"
          min={today}
          value={date}
          onChange={(e) => setDate(e.target.value)}
        />
      </Field>
      <div className="rc-muted">有日期才能加入行事曆，也會用當天班次估算。</div>
      <TimePair
        label={needAvail ? "可以看房的時間（必填）" : "可以看房的時間（選填）"}
        value={avail}
        onChange={setAvail}
      />

      {showJson && (
        <Field label='進階：JSON（例：{"candidates": {"物件ID": {"address": "..."}}}）'>
          <textarea
            className="rc-textarea"
            value={json}
            onChange={(e) => setJson(e.target.value)}
          />
        </Field>
      )}
      {jsonError && <div className="rc-warn">{jsonError}</div>}
      {missing !== null && !canSubmit && (
        <div className="rc-muted" role="status">
          {problems.join("；")}
        </div>
      )}
      <div className="rc-actions">
        <button className="rc-btn" disabled={disabled || !canSubmit} onClick={submit}>
          送出
        </button>
      </div>
    </>
  );
}
