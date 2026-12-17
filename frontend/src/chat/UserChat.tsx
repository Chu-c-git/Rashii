import { ImagePlus, Plus } from "lucide-react";
import { Fragment, Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import AgentRail from "./components/AgentRail";
import Composer from "./components/Composer";
import EmptyState from "./components/EmptyState";
import ItineraryCard from "./components/ItineraryCard";
import { agentByKey, userLabel } from "./lib/agentLabels";
import { loadDemoPhotos, type DemoCase } from "./lib/demoCases";
import { useFileDrop } from "./lib/useFileDrop";
import { usePhotoPicker } from "./lib/usePhotoPicker";
import { textOf, useChatSession } from "./useChatSession";
import { useMapTarget } from "./lib/mapTarget";
import { planKey, readConfirmRoute } from "./lib/tripRoute";
import type { TripStop } from "./types";
import { useTripCards } from "./useTripCards";
import { useAgentStatuses } from "./useAgentStatuses";
import "./chat.css";
import "./user-chat.css";

// MapLibre 與 deck.gl 很大，等到真的要顯示地圖才載入
const ListingMap = lazy(() => import("./components/ListingMap"));

/** 一般使用者版：左側角色列、中間對話、右側預留地圖（之後接上） */
export default function UserChat({ agentId }: { agentId: string }) {
  const {
    agent,
    messages,
    steps,
    running,
    error,
    text,
    setText,
    photos,
    setPhotos,
    sentPhotos,
    pendingPayload,
    endRef,
    interruptElement,
    send,
    newThread,
  } = useChatSession(agentId);
  const { statuses, busyKeys } = useAgentStatuses(steps, running);
  const picker = usePhotoPicker(photos, setPhotos);
  const { dragging, bind: dropProps } = useFileDrop((files) => void picker.addFiles(files));
  const [preparing, setPreparing] = useState(false);
  const lastUserId = [...messages].reverse().find((m) => m.role === "user")?.id ?? null;
  // 地圖目標由總控的分派節點寫進 state.location，串流中就會更新
  const mapTarget = useMapTarget(agent.state, lastUserId);
  // 手機版（<=820px）對話與地圖二選一；對話永遠掛載，切到地圖時只是被蓋住
  const [mobileView, setMobileView] = useState<"chat" | "map">("chat");
  const [mapShown, setMapShown] = useState(false);
  useEffect(() => {
    if (mobileView === "map") setMapShown(true);
  }, [mobileView]);
  const desktop = useDesktop();

  // 看房路線：等待確認的推薦路線優先，其次是排好的行程；之後估價或新對話會被後端／重置清掉
  const lastAssistantId = [...messages].reverse().find((m) => m.role === "assistant")?.id ?? null;
  const trips = useTripCards(agent.state, lastAssistantId, running);
  // 行程卡晚於訊息出現，出現時要再捲到底，才看得到卡片
  const cardCount = Object.keys(trips.cards).length;
  useEffect(() => {
    if (cardCount > 0) endRef.current?.scrollIntoView({ block: "end" });
  }, [cardCount, endRef]);
  const pendingRoute = useMemo(() => readConfirmRoute(pendingPayload), [pendingPayload]);
  const trip = pendingRoute ?? trips.live;
  const tripId = planKey(trip);
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  // 點某一站才載入那附近的歷史房源；換了一趟行程就失效（預設不載入）
  const [focus, setFocus] = useState<{
    tripId: string | null;
    key: string;
    lat: number;
    lng: number;
  } | null>(null);
  const activeFocus = focus && focus.tripId === tripId ? focus : null;
  const historyAt = useMemo(
    () => (activeFocus ? { lat: activeFocus.lat, lng: activeFocus.lng } : null),
    [activeFocus],
  );
  const onStopClick = useCallback(
    (stop: TripStop) => {
      const key = `${stop.day}:${stop.listingId}`;
      setFocus((f) =>
        f && f.tripId === tripId && f.key === key
          ? null
          : { tripId, key, lat: stop.lat, lng: stop.lng },
      );
    },
    [tripId],
  );

  // 手機版：地圖有新內容（路線或目標）但還沒看過時，在「地圖」切換鈕上顯示小圓點
  const contentKey = `${tripId ?? ""}|${mapTarget ? `${mapTarget.lat},${mapTarget.lng}` : ""}`;
  const [seenKey, setSeenKey] = useState("|");
  useEffect(() => {
    if (mobileView === "map") setSeenKey(contentKey);
  }, [mobileView, contentKey]);
  const mapUnseen = mobileView !== "map" && contentKey !== "|" && contentKey !== seenKey;

  /** 範例卡：照片先抓下來壓縮，再連同附帶的 state 一起送出 */
  async function runDemo(demo: DemoCase) {
    setPreparing(true);
    try {
      const pics = demo.photoUrls ? await loadDemoPhotos(demo.photoUrls) : [];
      send({ text: demo.text, photos: pics, state: demo.state });
    } catch {
      picker.setNotice("範例照片載入失敗，請再試一次。");
    } finally {
      setPreparing(false);
    }
  }

  const resetThread = () => {
    newThread();
    setText("");
    setPhotos([]);
    picker.setNotice("");
    trips.reset();
    setFocus(null);
    setHoverKey(null);
  };

  // 等待使用者回覆 interrupt 時不顯示「作業中」
  const busyNames = busyKeys.map((k) => userLabel(agentByKey(k))).join("、") || "Rashii 總控";

  return (
    <div className={`uc-root${mobileView === "map" ? " show-map" : ""}`}>
      <aside className="uc-rail">
        <AgentRail statuses={statuses} />
      </aside>

      <section className="uc-chat" {...dropProps}>
        <div className="uc-head">
          <span className="uc-title">Rashii 總控</span>
          <div className="uc-seg" role="group" aria-label="切換對話或地圖">
            {(["chat", "map"] as const).map((v) => (
              <button
                key={v}
                type="button"
                className={mobileView === v ? "on" : ""}
                aria-pressed={mobileView === v}
                onClick={() => setMobileView(v)}
              >
                {v === "chat" ? "對話" : "地圖"}
                {v === "map" && mapUnseen && (
                  <span className="uc-dot" role="img" aria-label="有新的地圖內容" />
                )}
              </button>
            ))}
          </div>
          <button className="chat-btn" onClick={resetThread}>
            <Plus size={15} /> 新對話
          </button>
        </div>

        <div className="chat-messages">
          {messages.length === 0 && (
            <EmptyState onPick={(d) => void runDemo(d)} disabled={running || preparing} />
          )}
          {messages.map((m) => (
            <Fragment key={m.id}>
              <div className={`chat-msg ${m.role}`}>
                {m.role === "assistant" ? (
                  <ReactMarkdown>{textOf(m.content)}</ReactMarkdown>
                ) : (
                  <>
                    {sentPhotos[m.id] && (
                      <div className="uc-msg-thumbs">
                        {sentPhotos[m.id].map((src, i) => (
                          <img key={i} src={src} alt={`附件照片 ${i + 1}`} />
                        ))}
                      </div>
                    )}
                    {textOf(m.content)}
                  </>
                )}
              </div>
              {trips.cards[m.id] && (
                <ItineraryCard
                  plan={trips.cards[m.id]}
                  live={planKey(trips.cards[m.id]) === tripId}
                  highlightKey={hoverKey}
                  onHover={setHoverKey}
                  onFocusStop={onStopClick}
                  focusedKey={activeFocus?.key ?? null}
                />
              )}
            </Fragment>
          ))}
          {interruptElement}
          {error && <div className="chat-error">{error}</div>}
          <div ref={endRef} />
        </div>

        <div className="uc-thinking" aria-live="polite">
          {running && !interruptElement && `${busyNames} 作業中…`}
        </div>

        <Composer
          text={text}
          onTextChange={setText}
          photos={photos}
          onPhotosChange={setPhotos}
          picker={picker}
          onSend={() => send()}
          running={running}
        />

        {dragging && (
          <div className="uc-drop" aria-hidden="true">
            <ImagePlus size={28} />
            放開以加入照片
          </div>
        )}
      </section>

      <section className="uc-map" aria-label="周邊歷史房源地圖">
        {/* 手機版沒開過地圖就不載入，省下流量 */}
        {(desktop || mapShown) && (
          <Suspense fallback={<p className="uc-map-loading">載入地圖…</p>}>
            <ListingMap
              target={mapTarget}
              visible={desktop || mobileView === "map"}
              trip={trip}
              highlightKey={hoverKey}
              onHoverStop={setHoverKey}
              onStopClick={onStopClick}
              historyAt={historyAt}
              focusedKey={activeFocus?.key ?? null}
            />
          </Suspense>
        )}
      </section>
    </div>
  );
}

/** 是否為桌機版版面（與 user-chat.css 的 820px 斷點一致） */
function useDesktop() {
  const [desktop, setDesktop] = useState(() => window.matchMedia("(min-width: 821px)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 821px)");
    const on = () => setDesktop(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return desktop;
}
