from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """所有設定從環境變數 / .env 讀取，程式碼內不寫死任何 key 或模型名稱。

    LANGSMITH_* 由 langsmith SDK 自行讀取環境變數，不需要在這裡定義。
    """

    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    google_api_key: str = ""
    gemini_model: str = ""
    gemini_timeout_sec: float = 60  # 單次請求逾時（秒）
    gemini_max_retries: int = 2  # 最多嘗試次數（含第一次）；逾時、429 等暫時性錯誤才重試
    google_maps_api_key: str = ""
    cors_origins: list[str] = ["http://localhost:4000"]
    data_dir: str = "/data"
    # Supabase：後端只做唯讀查詢，用 publishable（anon）key 即可，不要放進前端
    supabase_url: str = ""
    supabase_key: str = ""
    # 全組共用的 MCP server；留空時 Agent 在同一支程式內直接呼叫工具（單元測試、本機開發）
    mcp_url: str = ""  # 例：http://mcp:8100/mcp


@lru_cache
def get_settings() -> Settings:
    return Settings()
