"""測試一律不連外部服務：清掉 .env 帶進容器的 Google Maps、Supabase、MCP 設定。

需要這些服務的測試，請像 test_maps.py 一樣用 httpx.MockTransport 模擬。
"""

import os

for name in ("GOOGLE_MAPS_API_KEY", "SUPABASE_URL", "SUPABASE_KEY", "MCP_URL"):
    os.environ[name] = ""

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
