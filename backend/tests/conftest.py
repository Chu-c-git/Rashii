"""測試一律不連外部服務：清掉 .env 帶進容器的 Google Maps、Supabase、MCP 設定。

需要這些服務的測試，請像 test_maps.py 一樣用 httpx.MockTransport 模擬。
"""

import base64
import io
import os

from PIL import Image

for name in ("GOOGLE_MAPS_API_KEY", "SUPABASE_URL", "SUPABASE_KEY", "MCP_URL"):
    os.environ[name] = ""

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()


def make_photo(image_format: str = "JPEG", size: tuple[int, int] = (40, 30), **save_kwargs) -> str:
    """產生一張真的可以解碼的測試照片（data URL）。"""
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=image_format, **save_kwargs)
    payload = base64.b64encode(buffer.getvalue()).decode()
    return f"data:image/{image_format.lower()};base64,{payload}"
