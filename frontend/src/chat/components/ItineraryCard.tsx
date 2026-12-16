import { CalendarPlus, MapPin, Navigation } from "lucide-react";
import { memo, useState } from "react";
import { calendarUrl, legsOfDay, mapsDirUrl, taipeiToday } from "../lib/tripLinks";
import { dayColor, stopKey } from "../lib/tripRoute";
import type { TripPlan, TripStop } from "../types";
import "./itinerary-card.css";

interface Props {
  plan: TripPlan;
  /** 是不是地圖上目前顯示的那一趟；舊的行程卡連結照常能用，但不和地圖連動 */
  live: boolean;
  /** 目前高亮的站（stopKey），來自地圖或其他卡片的懸停 */
  highlightKey: string | null;
  onHover: (key: string | null) => void;
  /** 點站名：地圖飛到該站並載入周邊歷史房源 */
  onFocusStop: (stop: TripStop) => void;
  /** 目前載入歷史房源的站（stopKey） */
  focusedKey: string | null;
}

/** 對話裡的看房行程卡：每站一組「導航」與「加入日曆」連結（都是真的 <a>，不用 .ics 或 OAuth） */
function ItineraryCard({ plan, live, highlightKey, onHover, onFocusStop, focusedKey }: Props) {
  const days = ([1, 2] as const).filter((d) => plan.stops.some((s) => s.day === d));
  // 第 1 天預設用後端排定的日期，第 2 天由使用者自己選
  const [dates, setDates] = useState<Record<number, string>>({ 1: plan.date ?? "" });
  const today = taipeiToday();

  return (
    <section className="it-card" aria-label="看房行程">
      <header className="it-head">
        <strong>看房行程</strong>
        <span className="it-sub">時間為 Rashii 建議，請先與房東確認</span>
      </header>
      {days.map((day) => {
        const date = dates[day] || null;
        return (
          <div key={day} className="it-day">
            <div className="it-day-head">
              <span className="it-day-tag" style={{ background: dayColor(day) }}>
                {days.length > 1 ? `第 ${day} 天` : "看房日"}
              </span>
              <label className="it-date">
                日期
                <input
                  type="date"
                  min={today}
                  value={dates[day] ?? ""}
                  onChange={(e) => setDates({ ...dates, [day]: e.target.value })}
                />
              </label>
            </div>
            <ol className="it-stops">
              {legsOfDay(plan, day).map((leg) => {
                const { stop } = leg;
                const key = stopKey(stop);
                const cal = calendarUrl(leg, plan, date);
                return (
                  <li
                    key={key}
                    className={`it-stop${live && highlightKey === key ? " hl" : ""}`}
                    onMouseEnter={() => live && onHover(key)}
                    onMouseLeave={() => live && onHover(null)}
                    onFocus={() => live && onHover(key)}
                    onBlur={() => live && onHover(null)}
                  >
                    <span className="it-n" style={{ background: dayColor(day) }}>
                      {leg.index}
                    </span>
                    <div className="it-body">
                      <div className="it-time">
                        {stop.start}–{stop.end}
                      </div>
                      {live ? (
                        <button
                          type="button"
                          className={`it-title${focusedKey === key ? " on" : ""}`}
                          title="在地圖上看這附近的歷史房源"
                          onClick={() => onFocusStop(stop)}
                        >
                          {stop.title}
                        </button>
                      ) : (
                        <div className="it-title plain">{stop.title}</div>
                      )}
                      <div className="it-addr">
                        <MapPin size={12} /> {stop.address ?? "地址未提供"}
                      </div>
                      <div className="it-links">
                        <a
                          className="it-link"
                          href={mapsDirUrl(leg, plan.mode)}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          <Navigation size={13} /> Google Maps 導航
                        </a>
                        {cal ? (
                          <a
                            className="it-link"
                            href={cal}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            <CalendarPlus size={13} /> 加入 Google 日曆
                          </a>
                        ) : (
                          <span className="it-link disabled" aria-disabled="true">
                            <CalendarPlus size={13} /> 加入 Google 日曆
                            <span className="it-hint">先選看房日期</span>
                          </span>
                        )}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        );
      })}
      <footer className="it-foot">
        第 1 站從{plan.start.address ?? "你目前的位置"}
        出發；每一段各有一個導航連結（大眾運輸無法串多個停靠點）。
      </footer>
    </section>
  );
}

export default memo(ItineraryCard);
