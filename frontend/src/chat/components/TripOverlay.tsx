import type { Feature, FeatureCollection } from "geojson";
import { useMemo } from "react";
import { Marker, Layer, Source } from "react-map-gl/maplibre";
import { pathMidpoint } from "../lib/tripPaths";
import { dayColor, stopKey } from "../lib/tripRoute";
import type { TripPaths } from "../useTripPaths";
import type { TripPlan, TripStop } from "../types";

interface Props {
  plan: TripPlan;
  /** 各段的實際路線；沒有路線的段落畫直線 */
  paths: TripPaths;
  highlightKey: string | null;
  focusedKey: string | null;
  onStopClick: (stop: TripStop) => void;
  onHover: (key: string | null) => void;
}

const SOLID = ["transit", "drive", "bicycle"];
const solidFilter = ["any", ...SOLID.map((k) => ["==", ["get", "kind"], k])] as never;
const kindFilter = (k: string) => ["==", ["get", "kind"], k] as never;
const emph = (base: number, big: number) =>
  ["case", ["==", ["get", "emph"], 1], big, base] as never;

/**
 * 地圖上的看房路線（放在 <Map> 裡面）：編號標記、出發地標記，以及各段路線。
 * 有 Google 路線的段落畫實際路徑（大眾運輸／開車／騎車為實線，步行為點線），
 * 還沒載入或沒有路線的段落退回直線（虛線，只表示順序）。
 */
export default function TripOverlay({
  plan,
  paths,
  highlightKey,
  focusedKey,
  onStopClick,
  onHover,
}: Props) {
  const start = plan.start.location;
  const days = ([1, 2] as const).filter((d) => plan.stops.some((s) => s.day === d));
  // 被強調的是「抵達那一站」的那一段
  const emphKey = highlightKey ?? focusedKey;

  const lines = useMemo<FeatureCollection>(() => {
    const features: Feature[] = [];
    for (const { leg, route } of paths.legs) {
      const base = { color: dayColor(leg.day), emph: leg.toKey === emphKey ? 1 : 0 };
      if (!route) {
        features.push({
          type: "Feature",
          properties: { ...base, kind: "fallback" },
          geometry: {
            type: "LineString",
            coordinates: [
              [leg.from.lng, leg.from.lat],
              [leg.to.lng, leg.to.lat],
            ],
          },
        });
        continue;
      }
      for (const seg of route.segments) {
        features.push({
          type: "Feature",
          properties: { ...base, kind: seg.kind },
          // 後端是 [lat, lng]，GeoJSON 是 [lng, lat]
          geometry: { type: "LineString", coordinates: seg.path.map(([la, ln]) => [ln, la]) },
        });
      }
    }
    return { type: "FeatureCollection", features };
  }, [paths, emphKey]);

  // 大眾運輸路段的路線名稱標籤（放在路段中點）
  const pills = useMemo(
    () =>
      paths.legs.flatMap(({ leg, route }) =>
        (route?.segments ?? []).flatMap((seg, i) => {
          const text = seg.label ?? seg.vehicle;
          if (seg.kind !== "transit" || !text) return [];
          const mid = pathMidpoint(seg.path);
          const stops = seg.from_stop && seg.to_stop ? `：${seg.from_stop} → ${seg.to_stop}` : "";
          return [
            {
              id: `${leg.toKey}/${i}`,
              day: leg.day,
              text,
              title: `${text}${stops}`,
              color: seg.color ?? dayColor(leg.day),
              ...mid,
            },
          ];
        }),
      ),
    [paths],
  );

  return (
    <>
      <Source id="trip-route" type="geojson" data={lines}>
        <Layer
          id="trip-route-fallback"
          type="line"
          filter={kindFilter("fallback")}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{
            "line-color": ["get", "color"],
            "line-width": emph(2.5, 4),
            "line-opacity": 0.75,
            "line-dasharray": [2, 2],
          }}
        />
        <Layer
          id="trip-route-casing"
          type="line"
          filter={solidFilter}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{ "line-color": "#ffffff", "line-width": emph(7, 9.5), "line-opacity": 0.9 }}
        />
        <Layer
          id="trip-route-solid"
          type="line"
          filter={solidFilter}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{
            "line-color": ["get", "color"],
            "line-width": emph(4.5, 6.5),
            "line-opacity": ["case", ["==", ["get", "emph"], 1], 1, 0.85],
          }}
        />
        <Layer
          id="trip-route-walk"
          type="line"
          filter={kindFilter("walk")}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{
            "line-color": ["get", "color"],
            "line-width": emph(3.5, 5),
            "line-opacity": ["case", ["==", ["get", "emph"], 1], 1, 0.85],
            "line-dasharray": [0.1, 2],
          }}
        />
      </Source>

      {pills.map((p) => (
        <Marker key={p.id} longitude={p.lng} latitude={p.lat} anchor="center" style={{ zIndex: 4 }}>
          <div className="lm-seg" style={{ borderColor: p.color }} title={p.title}>
            {p.text}
          </div>
        </Marker>
      ))}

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
