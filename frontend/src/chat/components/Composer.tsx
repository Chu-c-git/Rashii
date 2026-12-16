import { ArrowUp, ImagePlus, X } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import type { usePhotoPicker } from "../lib/usePhotoPicker";
import type { PhotoDataUrl } from "../types";
import "./composer.css";

interface Props {
  text: string;
  onTextChange: (text: string) => void;
  photos: PhotoDataUrl[];
  onPhotosChange: (photos: PhotoDataUrl[]) => void;
  picker: ReturnType<typeof usePhotoPicker>;
  onSend: () => void;
  /** 執行中：仍可輸入與加照片，只是不能送出 */
  running: boolean;
}

/** 一般版輸入框：縮圖列＋自動長高的文字框＋加照片／送出按鈕 */
export default function Composer({
  text,
  onTextChange,
  photos,
  onPhotosChange,
  picker,
  onSend,
  running,
}: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const canSend = !running && !picker.busy && (!!text.trim() || photos.length > 0);

  // 依內容長高（CSS 以 max-height 限制約 6 行，超過後內部捲動）
  useLayoutEffect(() => {
    const el = areaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [text]);

  return (
    <div className="cp-wrap">
      {picker.notice && (
        <div className="cp-notice" role="status">
          {picker.notice}
        </div>
      )}
      <div className="cp-box">
        {photos.length > 0 && (
          <div className="cp-thumbs">
            {photos.map((src, i) => (
              <div className="cp-thumb" key={i}>
                <img src={src} alt={`照片 ${i + 1}`} />
                <button
                  type="button"
                  aria-label={`移除照片 ${i + 1}`}
                  onClick={() => onPhotosChange(photos.filter((_, j) => j !== i))}
                >
                  <X size={12} />
                </button>
              </div>
            ))}
          </div>
        )}
        <textarea
          ref={areaRef}
          className="cp-input"
          value={text}
          rows={1}
          aria-label="訊息"
          placeholder="輸入訊息，Enter 送出（Shift+Enter 換行）"
          onChange={(e) => onTextChange(e.target.value)}
          onPaste={(e) => {
            const files = [...e.clipboardData.files];
            if (!files.length) return;
            e.preventDefault();
            void picker.addFiles(files);
          }}
          onKeyDown={(e) => {
            // 注音／拼音選字時的 Enter 是確認選字，不能送出（keyCode 229 兼顧 Safari）
            if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.keyCode === 229)
              return;
            e.preventDefault();
            if (canSend) onSend();
          }}
        />
        <div className="cp-bar">
          <button
            type="button"
            className="cp-attach"
            aria-label="加入照片"
            title="加入照片"
            onClick={() => fileRef.current?.click()}
          >
            <ImagePlus size={18} />
            {photos.length > 0 && (
              <span className="cp-count">
                {photos.length}/{picker.max}
              </span>
            )}
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(e) => {
              void picker.addFiles([...(e.target.files ?? [])]);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className="cp-send"
            aria-label="送出"
            title={running ? "作業進行中，完成後才能送出" : "送出"}
            disabled={!canSend}
            onClick={onSend}
          >
            <ArrowUp size={18} />
          </button>
        </div>
      </div>
    </div>
  );
}
