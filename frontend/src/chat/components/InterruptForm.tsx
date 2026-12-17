import { useState } from "react";
import type { InterruptFormProps, PhotoDataUrl } from "../types";
import ConfirmForm from "./ConfirmForm";
import Field from "./FormField";
import ImageUpload from "./ImageUpload";
import NeedInfoForm from "./NeedInfoForm";
import "./chat-components.css";

type Payload<T extends string> = Extract<InterruptFormProps["payload"], { type: T }>;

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

const FORMS = {
  need_input: NeedInput,
  fill_gaps: FillGaps,
  need_info: NeedInfoForm,
  confirm: ConfirmForm,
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
