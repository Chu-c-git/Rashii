import base64
import io

import pytest
from PIL import Image

from app.tools.photo import PhotoError, prepare_photo
from tests.conftest import make_photo


def decode(data_url: str) -> Image.Image:
    prefix = "data:image/jpeg;base64,"
    assert data_url.startswith(prefix)
    image = Image.open(io.BytesIO(base64.b64decode(data_url[len(prefix) :])))
    assert image.format == "JPEG"
    return image


def payload_of(data_url: str) -> str:
    return data_url.split(",", 1)[1]


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP", "GIF", "BMP", "AVIF"])
def test_supported_formats_become_jpeg(image_format):
    assert decode(prepare_photo(make_photo(image_format))).size == (40, 30)


def test_declared_format_is_not_trusted():
    png = payload_of(make_photo("PNG"))
    decode(prepare_photo(png))  # 沒有前綴
    decode(prepare_photo(f"data:image/jpeg;base64,{png}"))  # 前綴寫錯


def test_whitespace_and_line_breaks_are_accepted():
    payload = payload_of(make_photo())
    decode(prepare_photo(f"  {payload[:20]}\n{payload[20:]}  "))


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((2048, 1024), (1024, 512)),
        ((1000, 3000), (341, 1024)),
        ((1024, 1024), (1024, 1024)),  # 邊界：剛好上限
        ((100, 50), (100, 50)),  # 不放大
    ],
)
def test_long_edge_is_limited(size, expected):
    assert decode(prepare_photo(make_photo(size=size))).size == expected


def test_exif_orientation_is_applied_and_exif_removed():
    exif = Image.Exif()
    exif[0x0112] = 6  # 需順時針轉 90 度
    image = decode(prepare_photo(make_photo(size=(40, 30), exif=exif)))
    assert image.size == (30, 40)
    assert not image.getexif()


def test_transparent_area_becomes_white():
    buffer = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buffer, format="PNG")
    image = decode(prepare_photo(base64.b64encode(buffer.getvalue()).decode()))
    assert min(image.getpixel((5, 5))) > 250


TRUNCATED = base64.b64encode(
    base64.b64decode(payload_of(make_photo(size=(400, 300))))[:-200]
).decode()


@pytest.mark.parametrize(
    "photo",
    [
        "",
        "not_base64!!",
        "data:image/webp;base64",  # 缺逗號與內容
        "data:image/jpeg;base64,",
        "https://example.com/a.jpg",
        base64.b64encode(b"hello").decode(),  # 不是圖片
        TRUNCATED,  # 傳到一半中斷的圖
    ],
)
def test_unusable_photo_raises(photo):
    with pytest.raises(PhotoError):
        prepare_photo(photo)
