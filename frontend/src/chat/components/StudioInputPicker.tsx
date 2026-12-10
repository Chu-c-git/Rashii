import { useEffect, useState } from "react";
import type { StudioInput } from "../types";
import "./chat-components.css";

interface Props {
  graph: string;
  onPick: (input: StudioInput) => void;
}

/** 從 backend/studio_inputs 挑一組測試輸入 */
export default function StudioInputPicker({ graph, onPick }: Props) {
  const [inputs, setInputs] = useState<StudioInput[]>([]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setSelected("");
    setError("");
    fetch(`/api/agui/studio-inputs?graph=${encodeURIComponent(graph)}`)
      .then((r) => (r.ok ? (r.json() as Promise<StudioInput[]>) : Promise.reject(r.status)))
      .then((list) => !cancelled && setInputs(list))
      .catch(() => !cancelled && setError("無法載入測試輸入"));
    return () => {
      cancelled = true;
    };
  }, [graph]);

  const current = inputs.find((i) => i.name === selected);

  return (
    <div>
      <select
        className="rc-select"
        value={selected}
        onChange={(e) => {
          setSelected(e.target.value);
          const picked = inputs.find((i) => i.name === e.target.value);
          if (picked) onPick(picked);
        }}
      >
        <option value="">{inputs.length ? "選擇測試輸入…" : "（沒有測試輸入）"}</option>
        {inputs.map((i) => (
          <option key={i.name} value={i.name} title={i.description}>
            {i.name}
          </option>
        ))}
      </select>
      {error && <div className="rc-warn">{error}</div>}
      {current && (
        <div className="rc-picker-desc">
          <div className="rc-muted">{current.description}</div>
          {current.issues.length > 0 && (
            <ul className="rc-muted">
              {current.issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          )}
          {current.has_photo_markers && (
            <div className="rc-warn">照片未展開，請先跑 build_inputs.py</div>
          )}
        </div>
      )}
    </div>
  );
}
