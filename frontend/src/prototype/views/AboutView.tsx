import { ChartColumn, CircleDollarSign, Compass, Navigation, ShieldCheck } from "lucide-react";

const ABOUT_CARDS = [
  {
    iconClass: "orange",
    Icon: ChartColumn,
    title: "看懂市場",
    description: "用真實成交紀錄建立區域行情，讓價格不再是黑箱。",
  },
  {
    iconClass: "blue",
    Icon: CircleDollarSign,
    title: "算出真實成本",
    description: "把租金、管理費、電費與通勤放在一起，看到完整的每月支出。",
  },
  {
    iconClass: "green",
    Icon: Navigation,
    title: "走一條順的路",
    description: "依照預約時段與交通距離，安排一日看房的最佳順序。",
  },
];

export default function AboutView({ onBack }: { onBack: () => void }) {
  return (
    <main className="subpage about-page">
      <div className="about-hero">
        <button className="back-button" onClick={onBack}>
          ← 回到首頁
        </button>
        <div className="about-mark">
          <Compass size={34} />
        </div>
        <span className="section-kicker">ABOUT RASHII</span>
        <h1>
          租屋不該只靠
          <br />
          <em>一點運氣。</em>
        </h1>
        <p>
          Rashii
          是一個以資料為基礎的租屋決策工具，讓每個正在找房的人，都能更清楚地知道自己正在選擇什麼。
        </p>
      </div>
      <div className="about-content">
        <div className="about-intro">
          <span className="section-kicker">WHY WE BUILT THIS</span>
          <h2>
            把分散的資訊，
            <br />
            整理成你的下一步。
          </h2>
          <p>
            我們從租屋族最常遇到的三個問題出發：不知道價格合不合理、算不清每月真正支出，以及看房行程總是很難安排。Rashii
            將公開市場資料、照片線索與生活偏好放在同一個體驗裡，陪你做出更有依據的選擇。
          </p>
        </div>
        <div className="about-cards">
          {ABOUT_CARDS.map(({ iconClass, Icon, title, description }) => (
            <div key={title}>
              <span className={`about-icon ${iconClass}`}>
                <Icon size={20} />
              </span>
              <h3>{title}</h3>
              <p>{description}</p>
            </div>
          ))}
        </div>
      </div>
      <div className="about-principle">
        <ShieldCheck size={23} />
        <div>
          <b>我們相信，最後的決定永遠在你手上。</b>
          <p>
            Rashii
            提供的是建議與比較基準，不替你聯絡房東、不替你簽約。所有照片只在使用期間處理，估價結果也會清楚標示資料來源與限制。
          </p>
        </div>
      </div>
      <div className="team-note">
        <span className="section-kicker">FROM OUR TEAM</span>
        <h2>
          希望你找到的，
          <br />
          <em>不只是房子，而是生活。</em>
        </h2>
        <div className="team-line">
          <span>Rashii Project Team</span>
          <span>資料 × 設計 × 生活觀察</span>
        </div>
      </div>
    </main>
  );
}
