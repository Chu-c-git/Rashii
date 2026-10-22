import { useState } from "react";
import type { ChangeEvent } from "react";
import {
  ArrowRight,
  CalendarDays,
  ChartColumn,
  Check,
  ChevronDown,
  CircleDollarSign,
  Clock3,
  Heart,
  Lightbulb,
  MapPin,
  Navigation,
  Plus,
  ShieldCheck,
  Sparkles,
  Upload,
  Zap,
} from "lucide-react";
import { IMAGES, LISTINGS } from "../data";

export default function EstimateView({
  saved,
  onToggleSave,
  onOpenCompare,
  onOpenRoute,
}: {
  saved: number[];
  onToggleSave: (index: number) => void;
  onOpenCompare: (index?: number) => void;
  onOpenRoute: () => void;
}) {
  const [uploadedImage, setUploadedImage] = useState(IMAGES.upload);
  const [hasEstimated, setHasEstimated] = useState(false);

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) setUploadedImage(URL.createObjectURL(file));
  };

  const handleEstimate = () => {
    setHasEstimated(true);
    document.getElementById("result")?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <main>
      <section className="hero-section">
        <div className="hero-copy">
          <div className="eyebrow">
            <Sparkles size={15} />
            {" 用資料，找到適合你的生活"}
          </div>
          <h1>
            讓每一次找房，
            <br />
            <em>都更接近理想。</em>
          </h1>
          <p>上傳你看到的房間，Rashii 幫你拆解價格、算出真實成本，還能安排一條不繞路的看房路線。</p>
          <div className="hero-stats">
            <div>
              <strong>
                12,840
                <span>+</span>
              </strong>
              <small>筆文山區行情</small>
            </div>
            <div>
              <strong>
                92
                <span>%</span>
              </strong>
              <small>估價命中率</small>
            </div>
            <div>
              <strong>
                3.6
                <span>hr</span>
              </strong>
              <small>平均省下時間</small>
            </div>
          </div>
        </div>
        <div className="hero-visual">
          <div className="visual-card visual-main">
            <img src={IMAGES.modern} alt="明亮的租屋客廳" />
            <div className="visual-label">
              <span className="live-dot" />
              {" 文山區・即時行情"}
            </div>
          </div>
          <div className="floating-card price-float">
            <span className="float-icon green">
              <CircleDollarSign size={19} />
            </span>
            <div>
              <small>附近行情中位數</small>
              <strong>
                {"NT$ 17,800 "}
                <i>/月</i>
              </strong>
            </div>
            <span className="trend">+2.4%</span>
          </div>
          <div className="floating-card route-float">
            <span className="float-icon blue">
              <Navigation size={18} />
            </span>
            <div>
              <small>今日看房安排</small>
              <strong>3 個物件・順路完成</strong>
            </div>
            <ArrowRight size={16} />
          </div>
          <div className="scribble">住得剛剛好</div>
        </div>
      </section>

      <section className="workspace-section" id="estimate">
        <div className="section-heading">
          <div>
            <span className="section-kicker">01 / 先從一個房間開始</span>
            <h2>這間房，值得這個價格嗎？</h2>
          </div>
          <span className="step-note">
            {"估價流程 "}
            <b>1</b>
            <i /> <b>2</b>
            <i /> <b>3</b>
          </span>
        </div>
        <div className="estimate-grid">
          <div className="upload-panel">
            <div className="panel-top">
              <div>
                <span className="tiny-label">PHOTO CHECK</span>
                <h3>放上你看到的房間</h3>
              </div>
              <span className="photo-count">1 / 3</span>
            </div>
            <label className="photo-drop">
              <img src={uploadedImage} alt="使用者上傳的房間" />
              <span className="photo-overlay">
                <span className="upload-circle">
                  <Upload size={17} />
                </span>
                <b>替換照片</b>
                <small>支援 JPG、PNG，單張 10MB 內</small>
              </span>
              <input type="file" accept="image/png,image/jpeg" onChange={handleFileChange} />
            </label>
            <div className="upload-tip">
              <Lightbulb size={16} />
              <span>
                <b>小提醒</b>
                {" 照片中有窗戶、衛浴或廚房，估價會更精準。"}
              </span>
            </div>
          </div>
          <div className="estimate-panel">
            <div className="panel-top">
              <div>
                <span className="tiny-label">YOUR PREFERENCES</span>
                <h3>告訴我們你的生活</h3>
              </div>
              <button className="clear-button">清除重填</button>
            </div>
            <div className="field-grid">
              <label>
                <span>希望區域</span>
                <div className="field">
                  <MapPin size={16} />
                  {"文山區 "}
                  <ChevronDown size={15} />
                </div>
              </label>
              <label>
                <span>預算上限</span>
                <div className="field">
                  <CircleDollarSign size={16} />
                  20,000 / 月
                </div>
              </label>
            </div>
            <div className="preference-row">
              <span>你最在意什麼？</span>
              <div className="pill-row">
                <button className="pill selected">採光好</button>
                <button className="pill">交通方便</button>
                <button className="pill">安靜</button>
              </div>
            </div>
            <button className="primary-button" onClick={handleEstimate}>
              {hasEstimated ? "重新估價" : "開始估價"} <ArrowRight size={18} />
            </button>
            <p className="privacy-note">
              <ShieldCheck size={14} />
              照片僅在本次使用期間處理，不會永久保存
            </p>
          </div>
        </div>
      </section>

      <section className={hasEstimated ? "result-section revealed" : "result-section"} id="result">
        <div className="section-heading">
          <div>
            <span className="section-kicker">02 / 你的 Rashii 報告</span>
            <h2>
              這間房的合理租金約為 <strong>NT$ 16,800–18,500</strong>
            </h2>
          </div>
          <span className="confidence">
            <Check size={15} />
            {" 信心度 92%"}
          </span>
        </div>
        <div className="result-grid">
          <div className="price-report">
            <div className="report-head">
              <div>
                <span>建議租金區間</span>
                <strong>
                  {"NT$ 16,800 "}
                  <i>—</i>
                  {" 18,500"}
                </strong>
              </div>
              <span className="fair-tag">價格合理</span>
            </div>
            <div className="range-bar">
              <span />
              <i />
              <b />
            </div>
            <div className="range-labels">
              <span>偏低</span>
              <span>文山區同類型行情</span>
              <span>偏高</span>
            </div>
            <div className="report-divider" />
            <div className="evidence-list">
              <div>
                <span className="evidence-icon">
                  <ChartColumn size={17} />
                </span>
                <p>
                  <b>同類型成交紀錄</b>
                  <small>近 6 個月・景美、木柵共 86 筆</small>
                </p>
                <strong>+ 4.8%</strong>
              </div>
              <div>
                <span className="evidence-icon">
                  <Zap size={17} />
                </span>
                <p>
                  <b>照片辨識到的條件</b>
                  <small>採光佳・獨立陽台・屋齡約 12 年</small>
                </p>
                <strong>+ 1.2%</strong>
              </div>
              <div>
                <span className="evidence-icon">
                  <Clock3 size={17} />
                </span>
                <p>
                  <b>你的每月真實成本</b>
                  <small>含管理費、電費與通勤交通</small>
                </p>
                <strong>NT$ 20,080</strong>
              </div>
            </div>
          </div>
          <div className="insight-card">
            <div className="insight-title">
              <span className="sparkle-icon">
                <Sparkles size={16} />
              </span>
              <b>Rashii 的觀察</b>
            </div>
            <p>
              這間房的開價落在市場合理範圍內，採光和交通是它的優勢。若電費為台電計價，整體性價比會再高一些。
            </p>
            <div className="reference">
              <span>資料參考</span>
              <b>實價登錄・591 租屋公開資料</b>
              <ArrowRight size={15} />
            </div>
          </div>
        </div>
        <div className="disclaimer">
          <ShieldCheck size={15} />
          以上為資料分析與生活成本試算，僅供租屋決策參考，不具鑑價效力。
        </div>
      </section>

      <section className="listings-section">
        <div className="section-heading">
          <div>
            <span className="section-kicker">03 / 附近還有這些</span>
            <h2>把喜歡的房子，放在一起比較</h2>
          </div>
          <button className="text-button" onClick={() => onOpenCompare()}>
            {"查看全部 "}
            <ArrowRight size={16} />
          </button>
        </div>
        <div className="listing-grid">
          {LISTINGS.map((listing, index) => (
            <article className="listing-card" key={listing.title}>
              <div className="listing-image">
                <img src={listing.image} alt={listing.title} />
                <span className="listing-tag">{listing.tag}</span>
                <button
                  className={saved.includes(index) ? "heart-button saved" : "heart-button"}
                  onClick={() => onToggleSave(index)}
                  aria-label="收藏物件"
                >
                  <Heart size={17} fill={saved.includes(index) ? "currentColor" : "none"} />
                </button>
              </div>
              <div className="listing-body">
                <div className="listing-title">
                  <div>
                    <h3>{listing.title}</h3>
                    <p>
                      <MapPin size={13} />
                      {listing.address}
                    </p>
                  </div>
                  <span className="match-score">
                    {listing.score}
                    <small>吻合</small>
                  </span>
                </div>
                <div className="listing-meta">
                  <span>{listing.distance}</span>
                  <span>
                    {"每月總成本 "}
                    <b>NT$ {listing.total}</b>
                  </span>
                </div>
                <div className="listing-footer">
                  <strong>
                    NT$ {listing.rent}
                    <small>{" / 月"}</small>
                  </strong>
                  <button onClick={() => onOpenCompare(index)}>
                    {"加入比較 "}
                    <Plus size={15} />
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="cta-strip">
        <div>
          <span className="section-kicker">NEXT STEP</span>
          <h2>
            找到喜歡的房子了？
            <br />
            <em>把看房路線也安排好。</em>
          </h2>
        </div>
        <button className="secondary-button" onClick={onOpenRoute}>
          {"規劃我的看房日 "}
          <CalendarDays size={17} />
        </button>
      </section>
    </main>
  );
}
