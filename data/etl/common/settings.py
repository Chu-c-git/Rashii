"""ETL 共用設定：從 repo 根目錄的 .env 讀取，程式碼內不寫死任何 key 或 URL。"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DATA_DIR = Path(__file__).resolve().parents[2]  # data/
REPO_ROOT = DATA_DIR.parent
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

load_dotenv(REPO_ROOT / ".env")


@dataclass(frozen=True)
class SupabaseSettings:
    url: str
    secret: str  # service_role / secret key，僅供 ETL 寫入使用


def get_supabase_settings() -> SupabaseSettings:
    url = os.environ.get("SUPABASE_URL", "")
    secret = os.environ.get("SUPABASE_SECRET", "")
    if not url or not secret:
        raise RuntimeError("請在 .env 設定 SUPABASE_URL 與 SUPABASE_SECRET")
    return SupabaseSettings(url=url.rstrip("/"), secret=secret)
