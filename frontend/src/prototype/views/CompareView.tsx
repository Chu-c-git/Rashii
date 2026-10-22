import { ArrowRight, Check, Heart, MapPin } from "lucide-react";
import { LISTINGS } from "../data";

const STATION_PREFIXES = ["景美站 ", "政大站 ", "萬芳醫院站 "];

const MATCH_REASONS = [
  "採光與通風條件符合偏好",
  "租金落在區域合理範圍",
  "通勤成本低於你的平均預算",
];

export default function CompareView({
  saved,
  selected,
  onSelect,
  onBack,
}: {
  saved: number[];
  selected: number;
  onSelect: (index: number) => void;
  onBack: () => void;
}) {
  const savedListings = LISTINGS.filter((_, index) => saved.includes(index));
  const current = LISTINGS[selected];
  const stationDistance = STATION_PREFIXES.reduce(
    (text, prefix) => text.replace(prefix, ""),
    current.distance,
  );

  return (
    <main className="subpage">
      <div className="subpage-head">
        <button className="back-button" onClick={onBack}>
          ← 回到找房
        </button>
        <span className="section-kicker">SAVED COMPARISON</span>
        <h1>
          把選擇攤開來，
          <br />
          <em>答案會更清楚。</em>
        </h1>
        <p>從租金、生活成本到通勤時間，幫你把每個重要條件放在同一張桌上。</p>
      </div>
      <div className="compare-layout">
        <div className="compare-list">
          {savedListings.length === 0 ? (
            <div className="empty-state">
              <Heart size={28} />
              <h3>還沒有收藏的房子</h3>
              <p>回到找房頁，收藏幾個喜歡的物件吧。</p>
            </div>
          ) : (
            savedListings.map((listing) => {
              const index = LISTINGS.indexOf(listing);
              return (
                <button
                  key={listing.title}
                  className={selected === index ? "compare-item active" : "compare-item"}
                  onClick={() => onSelect(index)}
                >
                  <img src={listing.image} alt={listing.title} />
                  <div>
                    <b>{listing.title}</b>
                    <span>{listing.address}</span>
                    <strong>
                      NT$ {listing.rent}
                      <small>/月</small>
                    </strong>
                  </div>
                  <ArrowRight size={16} />
                </button>
              );
            })
          )}
        </div>
        {savedListings.length > 0 && (
          <div className="comparison-sheet">
            <div className="sheet-photo">
              <img src={current.image} alt={current.title} />
              <span>最符合你的偏好</span>
            </div>
            <div className="sheet-content">
              <span className="section-kicker">MATCH {current.score}%</span>
              <h2>{current.title}</h2>
              <p className="muted">
                <MapPin size={14} />
                {current.address}
              </p>
              <div className="comparison-metrics">
                <div>
                  <small>每月租金</small>
                  <b>NT$ {current.rent}</b>
                </div>
                <div>
                  <small>每月真實成本</small>
                  <b>NT$ {current.total}</b>
                </div>
                <div>
                  <small>到捷運站</small>
                  <b>{stationDistance}</b>
                </div>
              </div>
              <div className="good-list">
                {MATCH_REASONS.map((reason) => (
                  <p key={reason}>
                    <Check size={16} />
                    {reason}
                  </p>
                ))}
              </div>
              <button className="primary-button">
                安排看房 <ArrowRight size={17} />
              </button>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
