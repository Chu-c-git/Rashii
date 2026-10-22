import { useState, type ReactNode } from 'react';

type Props = {
  map: ReactNode;
  panel: ReactNode;
};

/**
 * RWD 版面：
 * - 手機（< md）：地圖全螢幕，面板是底部可收合的 bottom sheet
 * - 桌機（>= md）：左側固定寬度面板 + 右側地圖
 *
 * TODO(練習 7 進階)：bottom sheet 改成可拖曳調整高度（三段：收合 / 半開 / 全開）
 */
export default function AppShell({ map, panel }: Props) {
  const [open, setOpen] = useState(true);

  return (
    <div className="relative h-dvh w-full overflow-hidden md:flex">
      <aside
        className={`absolute inset-x-0 bottom-0 z-10 flex flex-col rounded-t-2xl bg-white shadow-2xl transition-[max-height] duration-300 md:static md:h-full md:max-h-none md:w-96 md:shrink-0 md:rounded-none md:border-r md:border-gray-200 md:shadow-none ${
          open ? 'max-h-[60dvh]' : 'max-h-12'
        }`}
      >
        <button
          type="button"
          className="flex h-12 shrink-0 items-center justify-center md:hidden"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-label={open ? '收合面板' : '展開面板'}
        >
          <span className="h-1.5 w-12 rounded-full bg-gray-300" />
        </button>
        <div className="flex-1 overflow-y-auto px-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:pt-4">
          {panel}
        </div>
      </aside>
      <main className="h-full w-full md:flex-1">{map}</main>
    </div>
  );
}
