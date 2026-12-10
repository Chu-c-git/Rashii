import { useRef, useState } from "react";
import { ImagePlus, X } from "lucide-react";
import type { PhotoDataUrl } from "../types";
import { compressImage } from "../lib/image";
import "./chat-components.css";

interface Props {
  photos: PhotoDataUrl[];
  onChange: (photos: PhotoDataUrl[]) => void;
  disabled?: boolean;
  max?: number;
}

/** 選檔／拖放／貼上照片，壓縮後以 data URL 回傳 */
export default function ImageUpload({ photos, onChange, disabled, max = 8 }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [error, setError] = useState("");

  async function addFiles(files: File[]) {
    const images = files.filter((f) => f.type.startsWith("image/"));
    if (!images.length) return;
    setError("");
    try {
      const added = await Promise.all(images.slice(0, max - photos.length).map(compressImage));
      onChange([...photos, ...added]);
    } catch {
      setError("照片讀取失敗，請換一張再試。");
    }
  }

  return (
    <div>
      <div
        className={`rc-upload-drop${over ? " over" : ""}${disabled || photos.length >= max ? " disabled" : ""}`}
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void addFiles([...e.dataTransfer.files]);
        }}
        onPaste={(e) => void addFiles([...e.clipboardData.files])}
      >
        <ImagePlus size={18} /> 點擊選擇、拖放或貼上照片（{photos.length}/{max}）
        <input
          ref={inputRef}
          type="file"
          accept="image/*"
          multiple
          hidden
          onChange={(e) => {
            void addFiles([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
      </div>
      {error && <div className="rc-warn">{error}</div>}
      {photos.length > 0 && (
        <div className="rc-thumbs">
          {photos.map((src, i) => (
            <div className="rc-thumb" key={i}>
              <img src={src} alt={`照片 ${i + 1}`} />
              <button
                type="button"
                aria-label="刪除"
                disabled={disabled}
                onClick={() => onChange(photos.filter((_, j) => j !== i))}
              >
                <X size={12} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
