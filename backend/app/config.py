from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """所有設定從環境變數 / .env 讀取，程式碼內不寫死任何 key 或模型名稱。

    LANGSMITH_* 由 langsmith SDK 自行讀取環境變數，不需要在這裡定義。
    """

    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    google_api_key: str = ""
    gemini_model: str = ""
    google_maps_api_key: str = ""
    cors_origins: list[str] = ["http://localhost:4000"]
    data_dir: str = "/data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
