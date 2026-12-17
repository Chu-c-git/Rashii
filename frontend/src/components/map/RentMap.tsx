import "maplibre-gl/dist/maplibre-gl.css";
import Map, { NavigationControl } from "react-map-gl/maplibre";
import { BASEMAP_STYLE, INITIAL_VIEW } from "./mapConfig";
import "./setupWorker";

/**
 * TODO(練習 7)：做成 3D 底圖
 *   1. 傾斜視角：INITIAL_VIEW 的 pitch 改成約 60，Map 加 maxPitch={85}
 *   2. 3D 建物：打開瀏覽器 DevTools，用 map.getStyle().layers 找有沒有 fill-extrusion 圖層
 *      - 有：確認在你要的縮放層級會顯示
 *      - 沒有：自己加 <Layer type="fill-extrusion" source="openmaptiles" source-layer="building"
 *        paint={{ 'fill-extrusion-height': ['get', 'render_height'], ... }} />
 *   3. 地形（貓空一帶有起伏，效果明顯）：
 *      - <Source id="terrain-dem" type="raster-dem" tiles={TERRAIN_DEM_TILES} encoding="terrarium" tileSize={256} maxzoom={15} />
 *      - Map 加上 terrain={{ source: 'terrain-dem', exaggeration: 1.5 }}
 *   4. 天空 / 霧化效果讓遠景更自然（MapLibre 的 sky 設定）
 *   5. 效能：手機上 3D 很吃 GPU，考慮在小螢幕降低 exaggeration 或關閉地形
 *
 * TODO(練習 7 進階)：用 DeckOverlay 疊上比較案例 ScatterplotLayer 與看房路線 PathLayer
 */
export default function RentMap() {
  return (
    <Map
      initialViewState={INITIAL_VIEW}
      mapStyle={BASEMAP_STYLE}
      style={{ width: "100%", height: "100%" }}
    >
      <NavigationControl position="top-right" visualizePitch />
    </Map>
  );
}
