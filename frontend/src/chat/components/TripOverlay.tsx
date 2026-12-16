import type { FeatureCollection } from "geojson";
import { Marker, Layer, Source } from "react-map-gl/maplibre";
import { dayColor, stopKey } from "../lib/tripRoute";
import type { TripPlan, TripStop } from "../types";

interface Props {
  plan: TripPlan;
  highlightKey: string | null;
  focusedKey: string | null;
  onStopClick: (stop: TripStop) => void;
  onHover: (key: string | null) => void;
}

/**
 * 地圖上的看房路線（放在 <Map> 裡面）：編號標記、出發地標記，以及依序連線。
 * 連線是直線，只表示順序，不是實際的行走路徑。
 */
export default function TripOverlay({
  plan,
  highlightKey,
  focusedKey,
  onStopClick,
  onHover,
}: Props) {
  const start = plan.start.location;
  const days = ([1, 2] as const).filter((d) => plan.stops.some((s) => s.day === d));
  // 每天各一條線，都從出發地開始（與導航連結一致）
  const lines: FeatureCollection = {
    type: "FeatureCollection",
    features: days.map((day) => ({
      type: "Feature",
      properties: { color: dayColor(day) },
      geometry: {
        type: "LineString",
        coordinates: [
          ...(start ? [[start.lng, start.lat]] : []),
          ...plan.stops.filter((s) => s.day === day).map((s) => [s.lng, s.lat]),
        ],
      },
    })),
  };

  return (
    <>
      <Source id="trip-route" type="geojson" data={lines}>
        <Layer
          id="trip-route-line"
          type="line"
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{
            "line-color": ["get", "color"],
            "line-width": 2.5,
            "line-opacity": 0.75,
            "line-dasharray": [2, 2],
          }}
        />
      </Source>

      {start && (
        <Marker
          longitude={start.lng}
          latitude={start.lat}
          anchor="center"
          style={{ zIndex: 6, pointerEvents: "none" }}
        >
          <div className="lm-start" title={plan.start.address ?? "出發地"}>
            起
          </div>
        </Marker>
      )}

      {days.flatMap((day) =>
        plan.stops
          .filter((s) => s.day === day)
          .map((stop, i) => {
            const key = stopKey(stop);
            return (
              <Marker
                key={key}
                longitude={stop.lng}
                latitude={stop.lat}
                anchor="center"
                style={{ zIndex: highlightKey === key ? 8 : 7 }}
              >
                <button
                  type="button"
                  className={`lm-stop${highlightKey === key ? " hl" : ""}${focusedKey === key ? " on" : ""}`}
                  style={{ background: dayColor(day) }}
                  aria-label={`第 ${day} 天第 ${i + 1} 站：${stop.title}（點擊看附近的歷史房源）`}
                  title={`${stop.start}–${stop.end} ${stop.title}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onStopClick(stop);
                  }}
                  onMouseEnter={() => onHover(key)}
                  onMouseLeave={() => onHover(null)}
                  onFocus={() => onHover(key)}
                  onBlur={() => onHover(null)}
                >
                  {i + 1}
                </button>
              </Marker>
            );
          }),
      )}
    </>
  );
}
