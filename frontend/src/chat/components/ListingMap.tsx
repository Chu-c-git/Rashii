import { H3HexagonLayer } from "@deck.gl/geo-layers";
import type { Layer, PickingInfo } from "@deck.gl/core";
import { Home, LocateFixed, Loader2 } from "lucide-react";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import Map, {
  AttributionControl,
  Marker,
  NavigationControl,
  type MapRef,
} from "react-map-gl/maplibre";
import { fetchComparables, type ComparableItem } from "../../api/client";
import DeckOverlay from "../../components/map/DeckOverlay";
import { BASEMAP_STYLE, INITIAL_VIEW } from "../../components/map/mapConfig";
import "../../components/map/setupWorker";
import {
  ROOM_FILTERS,
  countByRoomType,
  formatItemDate,
  groupByHex,
  rentDomain,
  type HexCell,
  type RoomFilter,
} from "../lib/groupByHex";
import type { MapTarget } from "../lib/mapTarget";
import { pathPoints } from "../lib/tripPaths";
import { planKey, planPoints } from "../lib/tripRoute";
import type { LatLng, TripPlan, TripStop } from "../types";
import { useTripPaths } from "../useTripPaths";
import TripOverlay from "./TripOverlay";
import "./listing-map.css";

const TARGET_ZOOM = 15.5;
const MAX_TOOLTIP_ITEMS = 5;

/** 由淺到深的黃→橘→紅，疊在淺色底圖上仍看得清楚 */
const RAMP: [number, number, number][] = [
  [254, 224, 139],
  [253, 174, 97],
  [244, 109, 67],
  [190, 40, 60],
  [110, 20, 70],
];
const rampCss = `linear-gradient(90deg, ${RAMP.map((c) => `rgb(${c})`).join(", ")})`;

function rampColor(t: number): [number, number, number] {
  const x = Math.min(1, Math.max(0, t)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(x));
  const f = x - i;
  return [0, 1, 2].map((k) => Math.round(RAMP[i][k] + (RAMP[i + 1][k] - RAMP[i][k]) * f)) as [
    number,
    number,
    number,
  ];
}

const fmt = (n: number) => Math.round(n).toLocaleString("zh-TW");
const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isCoarsePointer = () => window.matchMedia("(hover: none)").matches;

type Fetch =
  { status: "idle" | "loading" } | { status: "error" } | { status: "ok"; items: ComparableItem[] };

/** 載入某座標周邊的歷史房源；換座標或重試時中止舊請求，且只採用最新一次的結果 */
function useComparables(lat: number | null, lng: number | null) {
  const [state, setState] = useState<Fetch>({ status: "idle" });
  const [nonce, setNonce] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    if (lat === null || lng === null) {
      setState({ status: "idle" });
      return;
    }
    const ctl = new AbortController();
    const id = ++latest.current;
    setState({ status: "loading" });
    fetchComparables(lat, lng, ctl.signal)
      .then((res) => {
        if (id === latest.current) setState({ status: "ok", items: res.items });
      })
      .catch((e: Error) => {
        if (e.name !== "AbortError" && id === latest.current) setState({ status: "error" });
      });
    return () => ctl.abort();
  }, [lat, lng, nonce]);

  return { state, retry: () => setNonce((n) => n + 1) };
}

interface Hover {
  cell: HexCell;
  x: number;
  y: number;
}

/** 六角格懸停／點擊卡片：位置跟著游標，並限制在地圖面板內 */
function Tooltip({ hover, bounds }: { hover: Hover; bounds: HTMLElement | null }) {
  const ref = useRef<HTMLDivElement>(null);
  const { cell } = hover;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !bounds) return;
    const pad = 8;
    const gap = 14;
    const { width: cw, height: ch } = bounds.getBoundingClientRect();
    const { offsetWidth: w, offsetHeight: h } = el;
    let left = hover.x + gap;
    if (left + w > cw - pad) left = hover.x - gap - w;
    let top = hover.y + gap;
    if (top + h > ch - pad) top = hover.y - gap - h;
    el.style.left = `${Math.max(pad, Math.min(left, cw - w - pad))}px`;
    el.style.top = `${Math.max(pad, Math.min(top, ch - h - pad))}px`;
  }, [hover.x, hover.y, cell, bounds]);

  const shown = cell.items.slice(0, MAX_TOOLTIP_ITEMS);
  return (
    <div className="lm-tip" ref={ref} role="tooltip">
      <div className="lm-tip-head">
        {cell.count} 筆歷史房源・中位數 {fmt(cell.medianRent)} 元/月
      </div>
      <ul className="lm-tip-list">
        {shown.map((it) => (
          <li key={it.id}>
            <div className="lm-tip-row">
              <span>
                {it.room_type}
                {it.building_type ? `（${it.building_type}）` : ""}
              </span>
              <span className="lm-tip-date">{formatItemDate(it.date, it.date_precision)}</span>
            </div>
            <div className="lm-tip-row">
              <span>
                <strong>{fmt(it.rent_ntd)} 元/月</strong>
                <span className={`lm-kind ${it.price_kind === "成交價" ? "deal" : "ask"}`}>
                  {it.price_kind}
                </span>
              </span>
              <span className="lm-tip-meta">
                {[
                  it.area_ping != null && `${it.area_ping} 坪`,
                  it.floor != null && (it.floor < 0 ? `B${-it.floor}` : `${it.floor}F`),
                ]
                  .filter(Boolean)
                  .join("・")}
              </span>
            </div>
          </li>
        ))}
      </ul>
      {cell.count > shown.length && (
        <div className="lm-tip-more">還有 {cell.count - shown.length} 筆</div>
      )}
    </div>
  );
}

export interface ListingMapProps {
  /** 目標物件；null 代表尚未取得位置（或已按「新對話」） */
  target: MapTarget | null;
  /** 地圖目前是否可見（手機版切換時需要重算尺寸） */
  visible?: boolean;
  /**
   * 擴充點（下一項行程用）：額外的 deck.gl 圖層與 <Map> 內的子元件（編號停靠點 Marker 等），
   * 與歷史房源圖層並存，不必改動本元件。
   */
  extraLayers?: Layer[];
  children?: ReactNode;
  /** 看房路線：編號標記、連線，並讓視角框住所有點；null 表示沒有 */
  trip?: TripPlan | null;
  /** 高亮的站（stopKey），與對話裡的行程卡雙向連動 */
  highlightKey?: string | null;
  onHoverStop?: (key: string | null) => void;
  /** 點站點標記：由上層決定載入哪裡的歷史房源（historyAt） */
  onStopClick?: (stop: TripStop) => void;
  /** 要載入歷史房源的座標（點了某一站）；null 則只在有 target 時載入 */
  historyAt?: LatLng | null;
  /** historyAt 對應的站（stopKey），標記會畫外框 */
  focusedKey?: string | null;
}

const NO_OP = () => {};
const MODE_LABEL = { transit: "大眾運輸", driving: "開車", walking: "步行", bicycling: "騎車" };
const FIT_PADDING = { top: 70, bottom: 60, left: 50, right: 50 };

function ListingMap({
  target,
  visible = true,
  extraLayers,
  children,
  trip = null,
  highlightKey = null,
  onHoverStop = NO_OP,
  onStopClick = NO_OP,
  historyAt = null,
  focusedKey = null,
}: ListingMapProps) {
  const mapRef = useRef<MapRef>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const lat = target?.lat ?? null;
  const lng = target?.lng ?? null;
  const preferred = historyAt ? null : (target?.roomType ?? null);
  // 歷史房源的中心：點了路線上的某一站就用那一站，否則用目標物件
  const hLat = historyAt?.lat ?? lat;
  const hLng = historyAt?.lng ?? lng;
  const { state, retry } = useComparables(hLat, hLng);

  const [userFilter, setUserFilter] = useState<RoomFilter | null>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const [away, setAway] = useState(false);
  // 地圖載入完成才框路線：太早呼叫時容器尺寸還沒定，視角會算錯
  const [mapReady, setMapReady] = useState(false);
  const [panelEl, setPanelEl] = useState<HTMLElement | null>(null);

  const items = useMemo(() => (state.status === "ok" ? state.items : []), [state]);
  const counts = useMemo(() => countByRoomType(items), [items]);
  // 沒手動選過時：有房型且該房型有資料就預設它，否則看全部
  const filter: RoomFilter =
    userFilter ??
    (preferred && (ROOM_FILTERS as readonly string[]).includes(preferred) && counts[preferred]
      ? (preferred as RoomFilter)
      : "全部");
  const cells = useMemo(() => groupByHex(items, filter), [items, filter]);
  const domain = useMemo(() => rentDomain(cells), [cells]);
  const cellById = useMemo(() => new globalThis.Map(cells.map((c) => [c.h3, c])), [cells]);

  // 換物件或重置時，篩選與提示都回到預設
  useEffect(() => {
    setUserFilter(null);
    setHover(null);
  }, [hLat, hLng]);

  const flyTo = useCallback((t: { lat: number; lng: number }) => {
    const map = mapRef.current;
    if (!map) return;
    setAway(false);
    const view = { center: [t.lng, t.lat] as [number, number], zoom: TARGET_ZOOM };
    if (prefersReducedMotion()) map.jumpTo(view);
    else map.flyTo({ ...view, duration: 1800, essential: false });
  }, []);

  // 位置出現或改變就飛過去；清空（新對話）則回到政大一帶。
  // 初始值用掛載當下的位置：已有位置時視角由 initialViewState 決定，不必再飛
  const key = lat === null || lng === null ? null : `${lat},${lng}`;
  const shownKey = useRef(key);
  useEffect(() => {
    if (key === shownKey.current) return;
    shownKey.current = key;
    if (lat !== null && lng !== null) flyTo({ lat, lng });
    else {
      setAway(false);
      mapRef.current?.jumpTo({
        center: [INITIAL_VIEW.longitude, INITIAL_VIEW.latitude],
        zoom: INITIAL_VIEW.zoom,
      });
    }
  }, [key, lat, lng, flyTo]);

  // 有路線：視角框住所有點（換一趟行程才重新框，使用者自己拖動後不再搶回）
  const tripId = planKey(trip);
  const paths = useTripPaths(trip);
  const routed = useMemo(() => paths.legs.filter((l) => l.route !== null).length, [paths]);
  const pathPts = useMemo(
    () => pathPoints(paths.legs.flatMap((l) => (l.route ? [l.route] : []))),
    [paths],
  );
  const pathPtsRef = useRef<LatLng[]>([]);
  useEffect(() => {
    pathPtsRef.current = pathPts;
  }, [pathPts]);
  const fittedFor = useRef<string | null>(null);
  // 已把路線範圍納入視角的行程
  const fittedPaths = useRef<string | null>(null);
  const fitTrip = useCallback(
    (animate: boolean) => {
      const map = mapRef.current;
      const pts = trip ? [...planPoints(trip), ...pathPtsRef.current] : [];
      if (!map || pts.length === 0) return;
      if (pathPtsRef.current.length > 0) fittedPaths.current = tripId;
      map.resize(); // 容器剛顯示時尺寸可能還沒更新
      const lats = pts.map((p) => p.lat);
      const lngs = pts.map((p) => p.lng);
      map.fitBounds(
        [
          [Math.min(...lngs), Math.min(...lats)],
          [Math.max(...lngs), Math.max(...lats)],
        ],
        {
          padding: FIT_PADDING,
          maxZoom: 16,
          duration: animate && !prefersReducedMotion() ? 1200 : 0,
        },
      );
      setAway(false);
      // eslint-disable-next-line react-hooks/exhaustive-deps
    },
    [tripId],
  );
  useEffect(() => {
    if (!mapReady || !tripId || fittedFor.current === tripId) return;
    // 地圖元件剛掛載時 mapRef 可能還沒好，等到有了再框
    const id = requestAnimationFrame(() => {
      if (!mapRef.current) return;
      fittedFor.current = tripId;
      fitTrip(true);
    });
    return () => cancelAnimationFrame(id);
  }, [tripId, fitTrip, mapReady]);
  useEffect(() => {
    if (!tripId) {
      fittedFor.current = null;
      fittedPaths.current = null;
    }
  }, [tripId]);
  // 路線晚於站點載入：使用者還沒動過地圖才再框一次，把路線也框進來
  useEffect(() => {
    if (!tripId || pathPts.length === 0 || fittedPaths.current === tripId) return;
    if (fittedFor.current !== tripId || away) return;
    fitTrip(true);
  }, [tripId, pathPts, away, fitTrip]);

  // 點了某一站：飛到那一站（路線視角下也維持縮放不要太近）
  const historyKey = historyAt ? `${historyAt.lat},${historyAt.lng}` : null;
  useEffect(() => {
    if (historyAt) flyTo(historyAt);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyKey]);

  // 手機版從隱藏變可見：MapLibre 需要重算尺寸，並回到目標位置
  useEffect(() => {
    if (!visible) return;
    const id = requestAnimationFrame(() => {
      const map = mapRef.current;
      if (!map) return;
      map.resize();
      if (tripId && !away) fitTrip(false);
      else if (lat !== null && lng !== null && !away) {
        map.jumpTo({ center: [lng, lat], zoom: TARGET_ZOOM });
      }
    });
    return () => cancelAnimationFrame(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  const coarse = useRef(false);
  useEffect(() => {
    coarse.current = isCoarsePointer();
  }, []);

  // 圖層只隨資料／篩選重建；游標移動只更新 tooltip 狀態
  const layers = useMemo(
    () => [
      new H3HexagonLayer<HexCell>({
        id: "history-hex",
        data: cells,
        getHexagon: (d) => d.h3,
        extruded: false,
        filled: true,
        stroked: true,
        getFillColor: (d) => {
          const t = (d.medianRent - domain[0]) / (domain[1] - domain[0]);
          return [...rampColor(t), 165];
        },
        getLineColor: [70, 60, 55, 140],
        lineWidthUnits: "pixels",
        getLineWidth: 1,
        pickable: true,
        autoHighlight: true,
        // 深色半透明：白色高亮會和白底的釘子標籤糊在一起
        highlightColor: [31, 95, 91, 70],
        updateTriggers: { getFillColor: [domain[0], domain[1]] },
        onHover: (info: PickingInfo<HexCell>) => {
          if (coarse.current) return;
          setHover(info.object ? { cell: info.object, x: info.x, y: info.y } : null);
        },
        onClick: (info: PickingInfo<HexCell>) => {
          if (!coarse.current) return;
          setHover(info.object ? { cell: info.object, x: info.x, y: info.y } : null);
        },
      }),
      ...(extraLayers ?? []),
    ],
    [cells, domain, extraLayers],
  );

  // 觸控時點地圖其他地方關閉卡片
  const closeTip = useCallback(() => {
    if (coarse.current) setHover(null);
  }, []);

  const activeHover =
    hover && cellById.get(hover.cell.h3) ? { ...hover, cell: cellById.get(hover.cell.h3)! } : null;
  const noTarget = target === null;

  return (
    <div className="lm-root">
      <div className="lm-filters" role="group" aria-label="房型篩選">
        {ROOM_FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            className={`lm-chip${f === filter ? " on" : ""}`}
            aria-pressed={f === filter}
            disabled={state.status !== "ok"}
            onClick={() => {
              setUserFilter(f);
              setHover(null);
            }}
          >
            {f}
            {state.status === "ok" && <span className="lm-chip-n">{counts[f] ?? 0}</span>}
          </button>
        ))}
      </div>

      <div
        className="lm-panel"
        ref={(el) => {
          panelRef.current = el;
          if (el !== panelEl) setPanelEl(el);
        }}
      >
        <Map
          ref={mapRef}
          initialViewState={
            target
              ? {
                  longitude: target.lng,
                  latitude: target.lat,
                  zoom: TARGET_ZOOM,
                  pitch: 0,
                  bearing: 0,
                }
              : INITIAL_VIEW
          }
          mapStyle={BASEMAP_STYLE}
          style={{ width: "100%", height: "100%" }}
          attributionControl={false}
          maxPitch={60}
          onMoveStart={(e) => {
            // originalEvent 只有使用者操作才有，程式飛行不算「離開」
            if (e.originalEvent) setAway(true);
          }}
          onClick={closeTip}
          onLoad={() => setMapReady(true)}
        >
          <AttributionControl compact={false} position="bottom-right" />
          <NavigationControl position="top-right" showCompass={false} />
          <DeckOverlay layers={layers} />
          {target && (
            <Marker
              longitude={target.lng}
              latitude={target.lat}
              anchor="bottom"
              // 標記要壓在六角格上面，但不擋住底下格子的懸停
              style={{ zIndex: 5, pointerEvents: "none" }}
            >
              <div
                className={`lm-pin${trip ? " compact" : ""}`}
                title={target.address ?? "目標房源"}
              >
                <span className="lm-pin-label">
                  {[target.roomType, target.rentNtd != null && `${fmt(target.rentNtd)} 元/月`]
                    .filter(Boolean)
                    .join("・") || "目標房源"}
                </span>
                <span className="lm-pin-dot">
                  <Home size={14} />
                </span>
              </div>
            </Marker>
          )}
          {trip && (
            <TripOverlay
              plan={trip}
              paths={paths}
              highlightKey={highlightKey}
              focusedKey={focusedKey}
              onStopClick={onStopClick}
              onHover={onHoverStop}
            />
          )}
          {children}
        </Map>

        {noTarget && !trip && <div className="lm-hint">找房時，這裡會顯示周邊的歷史房源</div>}

        <div className="lm-status" aria-live="polite">
          {state.status === "loading" && (
            <span className="lm-note">
              <Loader2 size={14} className="lm-spin" /> 載入歷史房源…
            </span>
          )}
          {state.status === "error" && (
            <span className="lm-note err">
              歷史房源暫時載入失敗
              <button type="button" className="lm-retry" onClick={retry}>
                重試
              </button>
            </span>
          )}
          {state.status === "ok" && items.length === 0 && (
            <span className="lm-note">這附近近兩年沒有歷史房源</span>
          )}
          {state.status === "ok" && items.length > 0 && cells.length === 0 && (
            <span className="lm-note">這附近近兩年沒有「{filter}」的歷史房源</span>
          )}
        </div>

        {away && (trip || target) && (
          <button
            type="button"
            className="lm-jump"
            onClick={() => (trip ? fitTrip(true) : target && flyTo(target))}
          >
            <LocateFixed size={14} /> {trip ? "回到行程" : "回到房源"}
          </button>
        )}

        {trip && (
          <div className="lm-trip-legend" aria-label="行程圖例">
            {paths.status === "loading" && <div>路線載入中…</div>}
            {paths.status !== "loading" && routed > 0 && (
              <>
                <div className="lm-trip-title">路線：Google 地圖建議</div>
                <div className="lm-trip-keys">
                  {trip.mode === "walking" ? null : (
                    <span>
                      <i className="lm-sw solid" aria-hidden="true" />
                      {MODE_LABEL[trip.mode]}
                    </span>
                  )}
                  {(trip.mode === "transit" || trip.mode === "walking") && (
                    <span>
                      <i className="lm-sw dotted" aria-hidden="true" />
                      步行
                    </span>
                  )}
                </div>
              </>
            )}
            {paths.status !== "loading" && routed < paths.legs.length && (
              <div>
                <span className="lm-trip-dash" aria-hidden="true" />
                虛線為直線示意，不是實際路線
              </div>
            )}
            {paths.status === "idle" && <div>連線僅表示順序</div>}
            {historyAt === null && <div>點編號可看那一站附近的歷史房源</div>}
          </div>
        )}

        {cells.length > 0 && (
          <div className="lm-legend" aria-label="租金色階">
            <div className="lm-legend-title">各格租金中位數（元/月）</div>
            <div className="lm-legend-bar" style={{ background: rampCss }} />
            <div className="lm-legend-scale">
              <span>{fmt(domain[0])}</span>
              <span>{fmt(domain[1])}</span>
            </div>
          </div>
        )}

        {activeHover && <Tooltip hover={activeHover} bounds={panelEl} />}
      </div>
    </div>
  );
}

export default memo(ListingMap);
