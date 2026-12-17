# 評估操作指南（練習 11）

這份文件教你在自己的電腦上重跑評估。結果與解讀請看 [evaluation_results.md](evaluation_results.md)。

評估分兩部分：

1. **三組對照**：同樣 30 筆 591 刊登，比較 A（直接問 Gemini）、B（空間 → 行情，沒有 Critic）、C（完整估價圖，含 Critic）的租金估價準確度。
2. **行為檢查**：Google Sheet「黃金資料集」的 Single Agent 15 案例＋End to End 5 案例，用寫死的規則檢查，每項結果是 pass、fail 或 not_verified。

程式在 `backend/eval/`，結果摘要在 `backend/eval/results/`（只有文字，可進 git）。

## 事前準備

- `docker compose up -d` 已啟動（評估在 `backend` 容器內執行）。
- `.env` 有 `GOOGLE_API_KEY`、`GOOGLE_MAPS_API_KEY`、`SUPABASE_*`、`LANGSMITH_API_KEY`。**不要把金鑰貼進任何指令或文件。**
- `data/raw/eval_591/`（`listings.json` 與 `photos/`）已放好；這個資料夾不進 git。
- 行為檢查的 S-02 需要兩張非房屋照片，放在 `data/raw/eval_misc/`（`cat.jpg`、`meal.jpg`，來源見同資料夾的 `SOURCES.txt`）。

容器內路徑：`/app` 是 `backend/`，`/data` 是 `data/`。下面的指令都在專案根目錄用 PowerShell 執行。

### 為什麼要另外啟動 MCP

行情查詢（Market）透過 MCP 伺服器。評估會用**目前的程式碼**自己起一個 MCP，避免用到舊容器裡尚未更新的版本。評估指令用環境變數 `MCP_URL` 指到它，只影響評估程序，不會改你的容器設定。

```powershell
# 1. 在 backend 容器內另外啟動 MCP（背景執行，埠 8101）
docker compose exec -d backend python -m eval.cli mcp-serve --port 8101

# 2. 之後的指令都帶這兩個環境變數
$e = "-e","MCP_URL=http://localhost:8101/mcp","-e","PYTHONUTF8=1"

# 3. 檢查環境（資料、照片、金鑰是否設定、Supabase 唯讀、MCP、LangSmith、遮蔽是否生效）
docker compose exec @e backend python -m eval.cli check
```

`check` 全部要是 `[OK]` 才往下。評估跑完後，用下面的指令結束自己啟動的 MCP（不影響 `rashii-mcp` 容器）：

```powershell
docker compose exec backend python -c "import glob,os; [os.kill(int(p.split('/')[2]),15) for p in glob.glob('/proc/[0-9]*/cmdline') if b'mcp-serve' in open(p,'rb').read() and p.split('/')[2]!=str(os.getpid())]"
```

## 照片會去哪裡（隱私）

- 照片會送給 Gemini（估價本來就需要）。
- 照片**不能**進 LangSmith。評估程序用 `eval/redact.py` 的遮蔽 client：所有 inputs、outputs、metadata、error 在上傳前，把 data URL、`base64,`、200 字元以上的 base64 一律換成 `<image redacted>`。LangSmith 資料集只放文字與照片張數。
- 你自己的 `rashii-backend` 容器維持 `LANGSMITH_TRACING=false`；只有評估程序會開追蹤。
- 每次跑完用 `scan` 掃描（見下）。

## 一、三組對照

```powershell
# 建立（或沿用）LangSmith 資料集 rashii-eval-591-30；已存在不會重複建立
docker compose exec @e backend python -m eval.cli upload-dataset

# 先小量試跑 2 筆，確認流程與隱私（加 --no-langsmith 就只在本機跑）
docker compose exec @e backend python -m eval.cli run-arms --limit 2 --prefix smoke

# 完整跑 30 筆 × 三組，上傳成三個 experiment
docker compose exec @e backend python -m eval.cli run-arms

# 只重跑某幾筆或某幾組
docker compose exec @e backend python -m eval.cli run-arms --arms B C --ids R22513243 --no-langsmith

# 隱私掃描：抓出這些專案的所有 run，找圖片資料（experiment 名稱見 backend/eval/results 或執行輸出）
docker compose exec @e backend python -m eval.cli scan rashii-eval-A-baseline-495ff67f rashii-eval-B-no-critic-80939aae rashii-eval-C-full-a5809b24

# 產生摘要（本機 JSON，寫到 backend/eval/results/arms_summary.json）
# --exclude 是敏感度分析，排除確認為社會住宅的 R22482700
docker compose exec @e backend python -m eval.cli summary --exclude R22482700
```

說明：

- 每筆結果會快取在 `data/processed/eval/{baseline,spatial,arm_b,arm_c}/`。中斷後直接重跑同一個指令就會**續跑**，已完成的不會再呼叫 Gemini。要強制重跑加 `--no-cache`。
- Gemini 暫時失敗（429、503 high demand、逾時）會等 30、60、120 秒重試；仍失敗就停止並回報，**失敗結果不會寫入快取**。
- C 組沿用 B 組同一份空間分析與地理編碼結果（`update_state(..., as_node="spatial")` 後從 market 往下跑），所以 B、C 的差異只來自 Critic。
- 各物件、各組的結果表：`data/processed/eval/arms_per_listing.csv`；LangSmith experiment 對應：`data/processed/eval/langsmith_experiments.json`。

### 在 LangSmith 看與比較

1. 開 LangSmith → Datasets & Experiments → `rashii-eval-591-30`。
2. 勾選 `rashii-eval-A-baseline-…`、`…B-no-critic-…`、`…C-full-…` 三個 experiment，按 Compare，可逐筆並排看每個物件三組的估價與誤差。
3. 點單一 run 可看巢狀 trace（空間 → 行情 → Critic 的每一步）。照片欄位會顯示 `<image redacted>`，這是正常的。
4. 注意：`critic_error_change_vs_b` 這個 evaluator 對不適用的物件回傳 None，介面上的平均顯示 0 會誤導，請以本機 `arms_summary.json` 為準。

## 二、行為檢查

```powershell
# 全部跑（Single Agent 15 案例＋E2E 5 案例）。S-*、E-* 各跑 3 次，其他跑 1 次
docker compose exec @e backend python -m eval.cli behavior

# 只跑指定案例
docker compose exec @e backend python -m eval.cli behavior D-01 S-02 E-03

# 忽略已存結果重跑
docker compose exec @e backend python -m eval.cli behavior S-01 --no-cache

# 產生彙總（backend/eval/results/behavior_summary.json 與 data/processed/eval/behavior_checks.csv）
docker compose exec @e backend python -m eval.cli behavior-summary
```

- 每個檢查引用表格原文，狀態為 `pass`／`fail`／`not_verified`。`not_verified` 表示這次執行無法確認（例如需要人看圖、或即時資料沒有觸發該情境），**不算通過**，彙總另列。
- 一個檢查要 3 次都通過才算通過；另外有「每次執行」的通過率。
- 單次結果在 `data/processed/eval/behavior/<案例>_run<N>.json`。
- 行為檢查**沒有**上傳 LangSmith，本機 JSON／CSV 是唯一來源（沒有 trace，也就沒有照片外流的風險）。

## 常見錯誤

| 現象 | 原因與處理 |
| --- | --- |
| `503 UNAVAILABLE ... high demand` | Gemini 暫時過載。程式會自動等待重試；若整批停止，過幾分鐘直接重跑同一指令續跑。 |
| `429` / quota | 額度用完。等一下再續跑；不要連續重跑。 |
| `check` 的 MCP 顯示連不上 | 沒有先啟動 `mcp-serve`，或 `$e` 的埠與啟動的埠不同。 |
| 路徑被改成 `C:/Program Files/Git/...` | 在 Git Bash 傳容器路徑時需設 `MSYS_NO_PATHCONV=1`；本文件用 PowerShell 不會遇到。 |
| 中文亂碼 | 指令要帶 `-e PYTHONUTF8=1`。 |
| S-02 找不到照片 | 缺 `data/raw/eval_misc/cat.jpg`、`meal.jpg`。 |

## 重要提醒

- 本分支修正了 `SupabaseRentalRepository.find_comparables`：以前用 `R` 開頭的 591 編號排除自己會失效。此修正在容器內的 MCP 伺服器需要重新載入才會生效，**請自行執行 `docker compose restart mcp`**，你平常使用的 app 才會用到修正後的版本（評估期間我沒有重啟你的容器）。
- 評估用的 30 筆真值是**刊登開價**，不是成交價（見結果文件）。
