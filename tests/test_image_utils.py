"""image_utils の単体テスト。"""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO

import pytest
from PIL import Image

from src.image_utils import build_upload_image_path, prepare_image_for_upload


def _encode_image(img: Image.Image, fmt: str, exif_bytes: bytes | None = None) -> bytes:
    buf = BytesIO()
    kwargs = {"exif": exif_bytes} if exif_bytes else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def test_prepare_large_jpeg_resizes_to_max_edge() -> None:
    raw = _encode_image(Image.new("RGB", (2400, 1200), color=(20, 100, 200)), "JPEG")
    out_bytes, ext = prepare_image_for_upload(raw, "photo.jpg")

    assert ext == "jpg"
    with Image.open(BytesIO(out_bytes)) as result:
        assert max(result.size) == 1600
        assert result.size == (1600, 800)


def test_prepare_jpeg_applies_exif_orientation() -> None:
    img = Image.new("RGB", (400, 200), color=(255, 0, 0))
    exif = Image.Exif()
    exif[274] = 6  # Orientation: Rotate 90 CW -> 表示上 200x400 の縦長画像
    raw = _encode_image(img, "JPEG", exif_bytes=exif.tobytes())

    out_bytes, ext = prepare_image_for_upload(raw, "portrait.jpg")
    assert ext == "jpg"
    with Image.open(BytesIO(out_bytes)) as result:
        assert result.size == (200, 400)


def test_prepare_alpha_and_small_png_keeps_png() -> None:
    alpha_raw = _encode_image(Image.new("RGBA", (300, 300), color=(0, 255, 0, 128)), "PNG")
    out_alpha, ext_alpha = prepare_image_for_upload(alpha_raw, "alpha.png")
    assert ext_alpha == "png"
    with Image.open(BytesIO(out_alpha)) as result:
        assert result.mode == "RGBA"

    screen_raw = _encode_image(Image.new("RGB", (500, 300), color=(240, 240, 240)), "PNG")
    _, ext_screen = prepare_image_for_upload(screen_raw, "screenshot.png")
    assert ext_screen == "png"


def test_prepare_gif_keeps_original_bytes() -> None:
    raw = _encode_image(Image.new("P", (100, 100)), "GIF")
    out_bytes, ext = prepare_image_for_upload(raw, "anim.gif")
    assert ext == "gif"
    assert out_bytes == raw


def test_prepare_rejects_empty_or_corrupt_bytes() -> None:
    with pytest.raises(ValueError):
        prepare_image_for_upload(b"", "empty.jpg")
    with pytest.raises(ValueError):
        prepare_image_for_upload(b"not-an-image", "broken.jpg")


def test_build_upload_image_path_formats_jst() -> None:
    dt = datetime(2026, 12, 13, 14, 5, 9, tzinfo=timezone.utc)  # JST 23:05:09
    path = build_upload_image_path("PNG", now_jst=dt, rand_hex="ab12")
    assert path == "images/2026-12-13_230509_ab12.png"
