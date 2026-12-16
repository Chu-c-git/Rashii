import { setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

// MapLibre 6 用自己檔案的位置推算 worker 網址；經 Vite 打包後位置改變會 404，底圖變空白，
// 所以在這裡明確指定。任何用到地圖的元件都要先 import 這個檔案。
setWorkerUrl(workerUrl);
