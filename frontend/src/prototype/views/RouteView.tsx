import { Bell, CalendarDays, Check, Clock3, MapPin, Navigation, Sparkles } from "lucide-react";
import { useState } from "react";
import { LISTINGS } from "../data";

const TIME_SLOTS = ["09:00 - 12:00", "13:00 - 17:30", "18:00 - 21:00"];
const ARRIVAL_TIMES = ["13:30", "15:00", "16:30"];

const getTravelLabel = (index: number) =>
  index === 0 ? "從出發地 12 分鐘" : index === 1 ? "公車 12 分鐘" : "捷運 9 分鐘";

export default function RouteView({ onBack }: { onBack: () => void }) {
  const [date, setDate] = useState("2024-10-12");
  const [origin, setOrigin] = useState("景美捷運站");
  const [timeSlot, setTimeSlot] = useState("13:00 - 17:30");
  const [selectedIndexes, setSelectedIndexes] = useState<number[]>([0, 1, 2]);
  const [messageOpen, setMessageOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);

  const selectedListings = LISTINGS.filter((_, index) => selectedIndexes.includes(index));
  const dateLabel = new Date(`${date}T12:00:00`).toLocaleDateString("zh-TW", {
    month: "long",
    day: "numeric",
    weekday: "short",
  });
  const message = `您好，我對「${selectedListings[0]?.title ?? "這間房子"}」有興趣，想預約 ${dateLabel} ${timeSlot} 看房。請問這個時段方便嗎？謝謝！`;

  const toggleListing = (index: number) => {
    setSelectedIndexes((prev) =>
      prev.includes(index) ? prev.filter((i) => i !== index) : [...prev, index],
    );
  };

  const copyMessage = async () => {
    await navigator.clipboard.writeText(message);
    setCopied(true);
  };

  return (
    <main className="subpage route-page">
      <div className="subpage-head compact">
        <button className="back-button" onClick={onBack}>
          ← 回到找房
        </button>
        <span className="section-kicker">VIEWING DAY PLANNER</span>
        <h1>
          把想看的房子，
          <br />
          <em>排成你的一天。</em>
        </h1>
        <p>選擇日期、出發地點與可看時段，Rashii 會幫你安排順路的看房計畫。</p>
      </div>
      <div className="planner-settings">
        <div className="planner-setting">
          <CalendarDays size={16} />
          <label>
            看房日期
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
        </div>
        <div className="planner-setting">
          <Navigation size={16} />
          <label>
            從哪裡出發
            <input value={origin} onChange={(e) => setOrigin(e.target.value)} />
          </label>
        </div>
        <div className="planner-setting">
          <Clock3 size={16} />
          <label>
            可看房時段
            <select value={timeSlot} onChange={(e) => setTimeSlot(e.target.value)}>
              {TIME_SLOTS.map((slot) => (
                <option key={slot}>{slot}</option>
              ))}
            </select>
          </label>
        </div>
      </div>
      <div className="route-workspace">
        <div className="route-map">
          <div className="map-grid" />
          <div className="map-road road-one" />
          <div className="map-road road-two" />
          {selectedIndexes.map((listingIndex, order) => (
            <div key={listingIndex} className={`map-pin pin-${order + 1}`}>
              <span>{order + 1}</span>
            </div>
          ))}
          <div className="route-line" />
          <div className="map-caption">
            <Navigation size={15} /> {origin} → 文山區看房路線
          </div>
        </div>
        <div className="route-plan">
          <div className="route-toolbar">
            <div>
              <span className="tiny-label">{dateLabel.toUpperCase()}</span>
              <h3>你的看房安排</h3>
            </div>
            <span className="route-count">{selectedListings.length} 個物件</span>
          </div>
          <div className="route-property-picker">
            <div className="picker-label">
              <b>選擇想看的物件</b>
              <small>至少選擇一間，才能安排路線</small>
            </div>
            {LISTINGS.map((listing, index) => (
              <label
                key={listing.title}
                className={
                  selectedIndexes.includes(index) ? "property-check selected" : "property-check"
                }
              >
                <input
                  type="checkbox"
                  checked={selectedIndexes.includes(index)}
                  onChange={() => toggleListing(index)}
                />
                <span className="check-box">
                  <Check size={12} />
                </span>
                <img src={listing.image} alt={listing.title} />
                <span>
                  <b>{listing.title}</b>
                  <small>
                    <MapPin size={11} />
                    {listing.address}
                  </small>
                </span>
              </label>
            ))}
          </div>
          <div className="timeline">
            {selectedListings.length === 0 ? (
              <div className="route-empty">
                <Navigation size={20} />
                <p>
                  先選擇想看的物件
                  <br />
                  <small>你的路線會出現在這裡</small>
                </p>
              </div>
            ) : (
              selectedListings.map((listing, index) => (
                <div key={listing.title} className="timeline-row">
                  <div className="time-col">{ARRIVAL_TIMES[index]}</div>
                  <div className="timeline-dot">
                    <span />
                  </div>
                  <div className="time-card">
                    <div>
                      <span className="order-label">
                        0{index + 1}{" "}
                        {index === 0
                          ? "首先抵達"
                          : index === selectedListings.length - 1
                            ? "最後一站"
                            : "接著前往"}
                      </span>
                      <h4>{listing.title}</h4>
                      <p>
                        <MapPin size={13} />
                        {listing.address}
                      </p>
                    </div>
                    <span className="duration">{getTravelLabel(index)}</span>
                  </div>
                </div>
              ))
            )}
          </div>
          <div className="route-note">
            <Check size={16} />
            <span>
              <b>{selectedListings.length > 0 ? "這條路線可以順利完成" : "還沒有選擇物件"}</b>
              <small>
                從 {origin} 出發・可看時段 {timeSlot}
              </small>
            </span>
          </div>
          <div className="route-actions">
            <button
              className="primary-button"
              disabled={selectedListings.length === 0}
              onClick={() => setSaved(true)}
            >
              {saved ? "已保存這份行程" : "保存這份行程"} <CalendarDays size={17} />
            </button>
            <button
              className="message-button"
              disabled={selectedListings.length === 0}
              onClick={() => setMessageOpen(!messageOpen)}
            >
              <Bell size={16} /> {messageOpen ? "收起預約訊息" : "準備聯絡房東"}
            </button>
          </div>
          {messageOpen && (
            <div className="landlord-message">
              <div className="message-heading">
                <span className="feature-icon orange">
                  <Sparkles size={16} />
                </span>
                <div>
                  <b>預約訊息草稿</b>
                  <small>確認內容後，再由你自行傳送給房東</small>
                </div>
              </div>
              <p>{message}</p>
              <div className="message-actions">
                <button onClick={copyMessage}>{copied ? "已複製訊息" : "複製訊息"}</button>
                <button className="message-confirm" onClick={() => setMessageOpen(false)}>
                  確認，稍後自行傳送
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
