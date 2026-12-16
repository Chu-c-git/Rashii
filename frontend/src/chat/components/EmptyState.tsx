import { DEMO_CASES, type DemoCase } from "../lib/demoCases";
import "./empty-state.css";

interface Props {
  onPick: (demo: DemoCase) => void;
  /** 準備照片或對話進行中時不能再點 */
  disabled: boolean;
}

/** 尚無訊息時的引導：一句說明加三張可直接送出的範例卡 */
export default function EmptyState({ onPick, disabled }: Props) {
  return (
    <div className="es-root">
      <h2 className="es-title">想找房？從這裡開始</h2>
      <p className="es-desc">
        Rashii 會看房間照片或 591 網址，估出合理租金、算好實際月支出，還能幫你排順路的看房行程。
      </p>
      <div className="es-cards">
        {DEMO_CASES.map((demo) => (
          <button
            key={demo.id}
            type="button"
            className="es-card"
            disabled={disabled}
            onClick={() => onPick(demo)}
          >
            <span className="es-card-title">{demo.title}</span>
            <span className="es-card-hint">{demo.hint}</span>
            {demo.photoUrls && (
              <span className="es-card-thumbs" aria-hidden="true">
                {demo.photoUrls.map((src) => (
                  <img key={src} src={src} alt="" />
                ))}
              </span>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}
