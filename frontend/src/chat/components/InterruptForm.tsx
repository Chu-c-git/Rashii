import { useState } from "react";
import type { InterruptFormProps, PhotoDataUrl } from "../types";
import ImageUpload from "./ImageUpload";
import "./chat-components.css";

type Payload<T extends string> = Extract<InterruptFormProps["payload"], { type: T }>;

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="rc-field">
      {label}
      {children}
    </label>
  );
}

function NeedInput({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload<"need_input">;
  const [photos, setPhotos] = useState<PhotoDataUrl[]>([]);
  const [address, setAddress] = useState("");
  const [rent, setRent] = useState("");
  const wants = (f: string) => (p.fields as string[]).includes(f);

  function submit() {
    const answer: Record<string, unknown> = {};
    if (wants("photos") && photos.length) answer.photos = photos;
    if (wants("address") && address.trim()) answer.address = address.trim();
    if (wants("asking_rent_ntd") && rent) answer.asking_rent_ntd = Number(rent);
    onResolve(answer);
  }

  return (
    <>
      <div>{p.reason}</div>
      {wants("photos") && (
        <Field label="照片">
          <ImageUpload photos={photos} onChange={setPhotos} disabled={disabled} />
        </Field>
      )}
      {wants("address") && (
        <Field label="地址">
          <input
            className="rc-input"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
        </Field>
      )}
      {wants("asking_rent_ntd") && (
        <Field label="開價（元/月）">
          <input
            className="rc-input"
            type="number"
            min={0}
            value={rent}
            onChange={(e) => setRent(e.target.value)}
          />
        </Field>
      )}
      <div className="rc-actions">
        <button className="rc-btn" disabled={disabled} onClick={submit}>
          送出
        </button>
      </div>
    </>
  );
}

function FillGaps({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload<"fill_gaps">;
  const [photos, setPhotos] = useState<PhotoDataUrl[]>([]);
  const [commute, setCommute] = useState("");
  const [mgmtFee, setMgmtFee] = useState("");

  const gaps = p.gaps ?? [];
  const askPhotos = gaps.some((g) => g.field === "photos");
  // user_profile 缺口沒帶 key（舊後端）時，沿用原本的通勤地址欄位
  const askCommute = gaps.some(
    (g) => g.field === "user_profile" && (g.key === undefined || g.key === "commute_address"),
  );
  const askMgmtFee = gaps.some((g) => g.field === "user_profile" && g.key === "mgmt_fee_monthly");
  const fee = mgmtFee.trim() === "" ? null : Number(mgmtFee);
  const feeValid = fee !== null && Number.isFinite(fee) && fee >= 0;

  function submit() {
    const answer: Record<string, unknown> = {};
    if (askPhotos && photos.length) answer.photos = photos;
    const profile: Record<string, unknown> = {};
    if (askCommute && commute.trim()) profile.commute_address = commute.trim();
    if (askMgmtFee && feeValid) profile.mgmt_fee_monthly = fee;
    if (Object.keys(profile).length) answer.user_profile = profile;
    onResolve(answer);
  }

  const canSubmit =
    (askPhotos && photos.length > 0) ||
    (askCommute && commute.trim() !== "") ||
    (askMgmtFee && feeValid);

  return (
    <>
      <ul>
        {p.questions.map((q) => (
          <li key={q}>{q}</li>
        ))}
      </ul>
      {askPhotos && (
        <Field label="補充照片">
          <ImageUpload photos={photos} onChange={setPhotos} disabled={disabled} />
        </Field>
      )}
      {askCommute && (
        <Field label="通勤地址（選填）">
          <input
            className="rc-input"
            value={commute}
            onChange={(e) => setCommute(e.target.value)}
          />
        </Field>
      )}
      {askMgmtFee && (
        <Field label="管理費（元/月，沒有請填 0）">
          <input
            className="rc-input"
            type="number"
            min={0}
            value={mgmtFee}
            onChange={(e) => setMgmtFee(e.target.value)}
          />
        </Field>
      )}
      <div className="rc-actions">
        <button className="rc-btn" disabled={disabled || !canSubmit} onClick={submit}>
          送出補充
        </button>
        <button
          className="rc-btn ghost"
          disabled={disabled}
          onClick={() => onResolve({ skip: true })}
        >
          略過
        </button>
      </div>
    </>
  );
}

/** questions 是字串陣列（understand_node 產生的中文問句）；回答用結構化欄位＋JSON 備援 */
function NeedInfo({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload<"need_info">;
  const [startAddress, setStartAddress] = useState("");
  const [from, setFrom] = useState("");
  const [until, setUntil] = useState("");
  const [json, setJson] = useState("");
  const [error, setError] = useState("");

  function submit() {
    const constraints: Record<string, unknown> = {};
    if (startAddress.trim()) constraints.start_address = startAddress.trim();
    if (from) constraints.available_from = from;
    if (until) constraints.available_until = until;
    let extra: Record<string, unknown> = {};
    if (json.trim()) {
      try {
        extra = JSON.parse(json);
      } catch {
        setError("JSON 格式錯誤");
        return;
      }
    }
    setError("");
    onResolve({
      candidates: {},
      ...extra,
      constraints: { ...constraints, ...((extra.constraints as object) ?? {}) },
    });
  }

  return (
    <>
      <ul>
        {p.questions.map((q, i) => (
          <li key={i}>{typeof q === "string" ? q : JSON.stringify(q)}</li>
        ))}
      </ul>
      {p.assumptions.length > 0 && (
        <div className="rc-muted">
          目前的假設：
          {p.assumptions.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join("；")}
        </div>
      )}
      <Field label="出發地點（地址）">
        <input
          className="rc-input"
          value={startAddress}
          onChange={(e) => setStartAddress(e.target.value)}
        />
      </Field>
      <div className="rc-actions">
        <Field label="可開始看房">
          <input
            className="rc-input"
            type="time"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </Field>
        <Field label="最晚看到">
          <input
            className="rc-input"
            type="time"
            value={until}
            onChange={(e) => setUntil(e.target.value)}
          />
        </Field>
      </div>
      <Field label='進階：JSON（例：{"candidates": {"物件ID": {"address": "..."}}}）'>
        <textarea className="rc-textarea" value={json} onChange={(e) => setJson(e.target.value)} />
      </Field>
      {error && <div className="rc-warn">{error}</div>}
      <div className="rc-actions">
        <button className="rc-btn" disabled={disabled} onClick={submit}>
          送出
        </button>
      </div>
    </>
  );
}

function Confirm({ payload, onResolve, disabled }: InterruptFormProps) {
  const p = payload as Payload<"confirm">;
  const rec = (p.recommendation ?? {}) as {
    summary?: string;
    cost?: { total_ntd?: number } | null;
    explanation?: string[];
  };

  return (
    <>
      {p.notice && <div className="rc-warn">{p.notice}</div>}
      <div className="rc-card">
        <strong>推薦方案</strong>
        <div>{rec.summary}</div>
        {rec.cost?.total_ntd != null && (
          <div className="rc-muted">總代價約 {rec.cost.total_ntd} 元</div>
        )}
        {rec.explanation?.map((line, i) => (
          <div className="rc-muted" key={i}>
            {line}
          </div>
        ))}
      </div>
      {p.landlord_drafts.length > 0 && (
        <div>
          <strong>給房東的訊息草稿</strong>
          {p.landlord_drafts.map((d, i) => {
            const draft = d as { listing_id?: string; text?: string };
            return (
              <pre className="rc-pre" key={i}>
                {draft.listing_id}：{draft.text ?? JSON.stringify(d)}
              </pre>
            );
          })}
        </div>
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

const FORMS = {
  need_input: NeedInput,
  fill_gaps: FillGaps,
  need_info: NeedInfo,
  confirm: Confirm,
};

/** 依 payload.type 顯示對應的 interrupt 表單 */
export default function InterruptForm(props: InterruptFormProps) {
  const Form = FORMS[props.payload.type];
  return (
    <div className="rc-card rc-form">
      <Form {...props} />
    </div>
  );
}
