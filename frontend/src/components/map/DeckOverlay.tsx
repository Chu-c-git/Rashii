import { MapboxOverlay, type MapboxOverlayProps } from "@deck.gl/mapbox";
import { useControl } from "react-map-gl/maplibre";

/**
 * 把 deck.gl 圖層疊在 MapLibre 上（放在 <Map> 裡面使用）。
 * interleaved: true 讓 deck.gl 圖層與 3D 建物正確遮擋。
 *
 * 用法（練習 7 進階）：
 *   <DeckOverlay interleaved layers={[new ScatterplotLayer({ ... })]} />
 */
export default function DeckOverlay(props: MapboxOverlayProps) {
  const overlay = useControl<MapboxOverlay>(() => new MapboxOverlay(props));
  overlay.setProps(props);
  return null;
}
