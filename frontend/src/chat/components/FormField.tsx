import type { ReactNode } from "react";

/** 表單欄位：標籤加輸入元件（樣式在 chat-components.css） */
export default function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="rc-field">
      {label}
      {children}
    </label>
  );
}
