import room1 from "../../assets/demo/room-1.jpg";
import room2 from "../../assets/demo/room-2.jpg";
import room3 from "../../assets/demo/room-3.jpg";
import { compressImage } from "./image";

/** 範例三間看房用的 591 物件編號；物件下架就抓不到，展示前要先確認還在（2026-12-17 確認過） */
export const SCHEDULE_DEMO_IDS = ["22445765", "22411387", "22446941"];

export interface DemoCase {
  id: string;
  title: string;
  /** 卡片上的簡短說明 */
  hint: string;
  text: string;
  /** 示範照片的網址（Vite 資源）；點擊時才轉成壓縮後的 data URL */
  photoUrls?: string[];
  /** 後端從 state 取地址與開價，不從文字解析，所以示範要一併帶入 */
  state?: Record<string, unknown>;
}

export const DEMO_CASES: DemoCase[] = [
  {
    id: "photos",
    title: "照片估租金",
    hint: "用 3 張房間照片與開價，估合理租金",
    text: "這間獨立套房在臺北市文山區指南路二段，開價 15,000 元，租金合理嗎？",
    photoUrls: [room1, room2, room3],
    state: { address: "臺北市文山區指南路二段64號", asking_rent_ntd: 15000 },
  },
  {
    id: "url",
    title: "591 網址評估",
    hint: "貼上一個 591 網址，看租金合不合理",
    text: "幫我看這間租金合不合理 https://rent.591.com.tw/22411387",
  },
  {
    id: "schedule",
    title: "一次安排三間看房",
    hint: "貼三個網址，排出順路的看房行程",
    text:
      SCHEDULE_DEMO_IDS.map((id) => `https://rent.591.com.tw/${id}`).join("\n") +
      "\n這週六下午 1 點到 6 點，從政大出發，幫我安排看房順序",
  },
];

/** 把示範照片抓下來壓縮成 data URL，與使用者上傳的照片走同一條路 */
export async function loadDemoPhotos(urls: string[]): Promise<string[]> {
  return Promise.all(
    urls.map(async (url) => {
      const blob = await (await fetch(url)).blob();
      return compressImage(new File([blob], "demo.jpg", { type: blob.type || "image/jpeg" }));
    }),
  );
}
