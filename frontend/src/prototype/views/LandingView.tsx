import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChartColumn,
  CircleDollarSign,
  MapPin,
  Navigation,
  Sparkles,
} from "lucide-react";
import { IMAGES } from "../data";

const LIVE_HIGHLIGHTS = [
  {
    label: "市場行情",
    value: "NT$ 16,800 – 18,500",
    note: "來自 86 筆附近成交紀錄",
    Icon: ChartColumn,
  },
  {
    label: "真實成本",
    value: "每月 NT$ 20,080",
    note: "租金、管理費、電費與通勤",
    Icon: CircleDollarSign,
  },
  {
    label: "看房行程",
    value: "3 個物件・順路完成",
    note: "總移動時間約 27 分鐘",
    Icon: Navigation,
  },
];

export default function LandingView({
  onStart,
  onAbout,
}: {
  onStart: () => void;
  onAbout: () => void;
}) {
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    const timer = window.setInterval(
      () => setActiveIndex((index) => (index + 1) % LIVE_HIGHLIGHTS.length),
      3200,
    );
    return () => window.clearInterval(timer);
  }, []);

  const active = LIVE_HIGHLIGHTS[activeIndex];

  return (
    <main className="landing-page">
      <div className="announcement-bar">
        <span className="announcement-pulse" /> Rashii POC 現已開放文山區試用{" "}
        <button onClick={onStart}>
          立即體驗 <ArrowRight size={13} />
        </button>
        <span className="announcement-mark">資料每日更新</span>
      </div>

      <section className="landing-hero">
        <div className="landing-hero-copy">
          <div className="eyebrow">
            <Sparkles size={15} /> 智慧租屋決策平台
          </div>
          <h1>
            找到一個家，
            <br />
            <em>不用只靠運氣。</em>
          </h1>
          <p>
            Rashii
            把市場行情、房間條件與生活成本整理在一起，讓你在看房之前，就先知道這個選擇值不值得。
          </p>
          <div className="landing-actions">
            <button className="start-button" onClick={onStart}>
              GET STARTED <ArrowRight size={17} />
            </button>
            <button className="learn-button" onClick={onAbout}>
              了解 Rashii <span>↘</span>
            </button>
          </div>
          <div className="landing-trust">
            <span className="trust-avatars">
              <i>林</i>
              <i>陳</i>
              <i>王</i>
            </span>
            <span>
              已有 <b>2,400+</b> 位租屋族開始更聰明地找房
            </span>
          </div>
        </div>

        <div className="landing-hero-art">
          <div className="landing-photo">
            <img src={IMAGES.modern} alt="舒適明亮的租屋客廳" />
            <span>
              <MapPin size={14} /> 台北市・文山區
            </span>
          </div>
          <div className="landing-sticker sticker-top">
            <Sparkles size={16} />
            <b>
              更有依據的
              <br />
              租屋決定
            </b>
          </div>
          <div className="landing-sticker sticker-bottom">
            <span className="float-icon green">
              <active.Icon size={15} />
            </span>
            <div>
              <small>{active.label}</small>
              <strong>{active.value}</strong>
            </div>
          </div>
          <div className="landing-live-card">
            <div className="live-card-head">
              <span>
                <i /> RASHII LIVE
              </span>
              <small>剛剛更新</small>
            </div>
            <b>{active.label}</b>
            <p>{active.note}</p>
            <div className="live-dots">
              {LIVE_HIGHLIGHTS.map((highlight, index) => (
                <button
                  key={highlight.label}
                  className={index === activeIndex ? "active" : ""}
                  onClick={() => setActiveIndex(index)}
                  aria-label={`查看${highlight.label}`}
                />
              ))}
            </div>
          </div>
          <div className="landing-doodle">
            看房之前
            <br />
            <b>先問 Rashii</b>
          </div>
        </div>
      </section>

      <section className="landing-proof">
        <div>
          <span className="proof-number">01</span>
          <b>看懂價格</b>
          <small>用真實成交資料，拆解每個租金數字。</small>
        </div>
        <div>
          <span className="proof-number">02</span>
          <b>算出成本</b>
          <small>租金之外，把管理費、電費與通勤一起算進來。</small>
        </div>
        <div>
          <span className="proof-number">03</span>
          <b>排好行程</b>
          <small>把想看的房子，排成一條不繞路的看房路線。</small>
        </div>
      </section>

      <section className="feature-section">
        <div className="feature-heading">
          <span className="section-kicker">WHAT RASHII DOES</span>
          <h2>找房，不只是在找一個地址。</h2>
          <p>我們把租屋過程中最需要判斷的三件事，做成清楚、可以比較的體驗。</p>
        </div>
        <div className="feature-grid">
          <article className="feature-card feature-card-main">
            <div className="feature-card-copy">
              <span className="feature-icon orange">
                <ChartColumn size={19} />
              </span>
              <span className="feature-index">01 / 市場行情</span>
              <h3>
                這個價格，
                <br />
                在合理範圍嗎？
              </h3>
              <p>上傳看到的房間，從照片條件與附近成交紀錄，得到有參考依據的租金區間。</p>
              <button onClick={onStart}>
                試算一間房 <ArrowRight size={15} />
              </button>
            </div>
            <div className="feature-mini-chart">
              <div className="chart-label">
                文山區近半年租金走勢 <b>+2.4%</b>
              </div>
              <div className="chart-bars">
                <i />
                <i />
                <i />
                <i />
                <i />
                <i />
                <i />
              </div>
            </div>
          </article>
          <article className="feature-card">
            <span className="feature-icon blue">
              <CircleDollarSign size={19} />
            </span>
            <span className="feature-index">02 / 真實成本</span>
            <h3>每月真正要花多少？</h3>
            <p>不只看租金，把電費、管理費與通勤支出一起放進比較。</p>
            <div className="cost-preview">
              <span>月租金</span>
              <b>NT$ 18,500</b>
              <span>+ 隱藏成本</span>
              <b className="cost-total">NT$ 2,680</b>
            </div>
          </article>
          <article className="feature-card">
            <span className="feature-icon green">
              <Navigation size={19} />
            </span>
            <span className="feature-index">03 / 看房行程</span>
            <h3>把一天留給喜歡的房子。</h3>
            <p>根據預約時間與交通距離，排出可以順利完成的看房路線。</p>
            <div className="route-preview">
              <span>13:30</span>
              <i />
              <b>景美河岸旁</b>
              <span>15:00</span>
              <i />
              <b>政大商圈</b>
            </div>
          </article>
        </div>
      </section>

      <section className="landing-process">
        <div>
          <span className="section-kicker">HOW IT WORKS</span>
          <h2>
            三個步驟，
            <br />
            <em>把不確定變少。</em>
          </h2>
        </div>
        <div className="process-steps">
          <div>
            <b>1</b>
            <span>上傳房間</span>
            <small>放上你正在考慮的房間照片</small>
          </div>
          <div>
            <b>2</b>
            <span>設定偏好</span>
            <small>告訴我們預算與你的生活需求</small>
          </div>
          <div>
            <b>3</b>
            <span>開始比較</span>
            <small>拿到行情、成本與行程建議</small>
          </div>
        </div>
      </section>

      <section className="landing-cta">
        <div>
          <span className="section-kicker">YOUR NEXT HOME STARTS HERE</span>
          <h2>
            準備好，重新想像
            <br />
            <em>找房這件事了嗎？</em>
          </h2>
        </div>
        <button className="start-button light" onClick={onStart}>
          開始使用 Rashii <ArrowRight size={17} />
        </button>
      </section>
    </main>
  );
}
