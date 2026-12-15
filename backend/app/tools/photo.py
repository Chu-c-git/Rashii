"""照片送進 LLM 前的檢查與標準化（純函式，不連網）。"""

import base64
import binascii
import io
import re

from PIL import Image, ImageOps

MAX_EDGE_PX = 1024  # 長邊上限（像素）；只縮小、不放大
JPEG_QUALITY = 85
# 只開放常見的點陣格式；不讓 Pillow 嘗試 EPS 等會呼叫外部程式的格式
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF")
_DATA_URL_PREFIX = re.compile(r"data:[^,]*;base64,", re.IGNORECASE)


class PhotoError(ValueError):
    """照片無法使用；訊息說明原因。"""


def prepare_photo(photo: str, max_edge_px: int = MAX_EDGE_PX) -> str:
    """把 base64 或 data URL 照片轉成長邊不超過 max_edge_px 的 JPEG data URL。

    實際解碼整張圖，不相信宣告的格式；無法使用時丟 PhotoError。
    重新編碼也會去掉 EXIF（可能含 GPS 位置）。
    """
    payload = "".join(_DATA_URL_PREFIX.sub("", photo.strip(), count=1).split())
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as e:
        raise PhotoError(f"不是有效的 base64：{e}") from e
    if not raw:
        raise PhotoError("照片內容是空的")

    try:
        with Image.open(io.BytesIO(raw), formats=ALLOWED_FORMATS) as image:
            image.draft("RGB", (max_edge_px, max_edge_px))  # 大張 JPEG 直接以較小尺寸解碼
            upright = ImageOps.exif_transpose(image)  # 手機照片的方向記在 EXIF
            upright.thumbnail((max_edge_px, max_edge_px))
            rgba = upright.convert("RGBA")
    except Exception as e:  # 損毀的圖檔會丟出各種例外（OSError、SyntaxError、struct.error…）
        raise PhotoError(f"無法開啟圖片：{type(e).__name__}") from e

    canvas = Image.new("RGB", rgba.size, "white")  # JPEG 沒有透明度，透明處補白
    canvas.paste(rgba, mask=rgba.getchannel("A"))
    buffer = io.BytesIO()
    canvas.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
