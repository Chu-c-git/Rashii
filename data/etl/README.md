# ETL（練習 9）

建議拆成兩支腳本：

1. `fetch_*.py`：下載原始資料到 `data/raw/`
2. `build_rentals.py`：清理、統一欄位（坪數、租金、房型、樓層、屋齡、經緯度）、篩選文山區，輸出到 `data/processed/rentals.parquet`

注意：實價登錄地址為區段化（如「XX路1~30號」），geocoding 只能得到近似座標，請保留 `geocode_precision` 欄位。
