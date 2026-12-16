import { useEffect, useRef, useState, type DragEvent } from "react";

const hasFiles = (e: { dataTransfer: DataTransfer | null }) =>
  !!e.dataTransfer && [...e.dataTransfer.types].includes("Files");

/**
 * 拖放檔案到某區塊：回傳是否正在拖曳與要綁到該區塊的事件。
 * 用計數器處理 dragenter/dragleave 在子元素間來回觸發的閃爍；只理會帶檔案的拖曳。
 * 同時在 window 擋掉預設行為，放開在區塊外也不會讓瀏覽器直接開啟圖片。
 */
export function useFileDrop(onFiles: (files: File[]) => void, enabled = true) {
  const [dragging, setDragging] = useState(false);
  const depth = useRef(0);

  useEffect(() => {
    const block = (e: globalThis.DragEvent) => {
      if (hasFiles(e)) e.preventDefault();
    };
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => {
      window.removeEventListener("dragover", block);
      window.removeEventListener("drop", block);
    };
  }, []);

  const reset = () => {
    depth.current = 0;
    setDragging(false);
  };

  // 拖曳在視窗外被取消（Esc）時 dragleave 不一定成對，window 的 drop/dragend 兜底
  useEffect(() => {
    window.addEventListener("drop", reset);
    window.addEventListener("dragend", reset);
    return () => {
      window.removeEventListener("drop", reset);
      window.removeEventListener("dragend", reset);
    };
  }, []);

  if (!enabled) return { dragging: false, bind: {} };

  return {
    dragging,
    bind: {
      onDragEnter: (e: DragEvent) => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        depth.current += 1;
        setDragging(true);
      },
      onDragOver: (e: DragEvent) => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
      },
      onDragLeave: (e: DragEvent) => {
        if (!hasFiles(e)) return;
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setDragging(false);
      },
      onDrop: (e: DragEvent) => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        reset();
        onFiles([...e.dataTransfer.files]);
      },
    },
  };
}
