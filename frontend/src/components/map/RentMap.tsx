import "maplibre-gl/dist/maplibre-gl.css";
import Map, { NavigationControl } from "react-map-gl/maplibre";
import { BASEMAP_STYLE, INITIAL_VIEW } from "./mapConfig";
import "./setupWorker";

/**
 * 地圖測試頁（/ui_test）的 2D 底圖，用來確認地圖與 RWD 版面。
 * 3D 視角、建物、地形與 deck.gl 圖層尚未加入，見 docs/roadmap.md。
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
