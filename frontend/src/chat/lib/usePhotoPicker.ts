import { useRef, useState } from "react";
import type { PhotoDataUrl } from "../types";
import { compressImage } from "./image";

export const MAX_PHOTOS = 8;

/**
 * 加入照片的共用邏輯：過濾非圖片、依上限截斷、壓縮、錯誤與提示訊息。
 * 一般版輸入框與 ImageUpload 共用，避免兩邊各寫一份。
 */
export function usePhotoPicker(
  photos: PhotoDataUrl[],
  onChange: (photos: PhotoDataUrl[]) => void,
  max = MAX_PHOTOS,
) {
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  // 壓縮是非同步的：用 ref 取最新的照片，連續加入時才不會互相蓋掉
  const latest = useRef(photos);
  latest.current = photos;

  async function addFiles(files: File[]) {
    if (!files.length) return;
    const images = files.filter((f) => f.type.startsWith("image/"));
    const skipped = images.length < files.length;
    const room = max - latest.current.length;
    if (!images.length) {
      setNotice("只能加入圖片檔。");
      return;
    }
    if (room <= 0) {
      setNotice(`最多 ${max} 張照片。`);
      return;
    }
    const accepted = images.slice(0, room);
    const notes: string[] = [];
    if (skipped) notes.push("已略過非圖片檔");
    if (accepted.length < images.length) notes.push(`最多 ${max} 張，只保留前 ${room} 張`);
    setNotice(notes.length ? `${notes.join("，")}。` : "");
    setBusy(true);
    try {
      const added = await Promise.all(accepted.map((f) => compressImage(f)));
      onChange([...latest.current, ...added].slice(0, max));
    } catch {
      setNotice("照片讀取失敗，請換一張再試。");
    } finally {
      setBusy(false);
    }
  }

  return { addFiles, notice, setNotice, busy, max };
}
