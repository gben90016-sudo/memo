"""スマホ写真のEXIF回転補正・リサイズ・アップロードパス生成ヘルパー。"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

ALLOWED_IMAGE_EXTENSIONS: tuple[str, ...] = ("png", "jpg", "jpeg", "webp", "gif")
MAX_IMAGE_EDGE = 1600
_PNG_KEEP_LIMIT_BYTES = 1_500_000
_JST = timezone(timedelta(hours=9))


def prepare_image_for_upload(
    raw_bytes: bytes,
    original_filename: str,
    max_edge: int = MAX_IMAGE_EDGE,
) -> tuple[bytes, str]:
    """アップロード用に画像を検証・EXIF回転補正・リサイズし、(bytes, ext) を返す。"""
    if not raw_bytes:
        raise ValueError("画像ファイルが空です。")

    try:
        with Image.open(BytesIO(raw_bytes)) as opened:
            opened.load()
            original_format = (opened.format or "").upper()
            ext_lower = Path(original_filename or "").suffix.lower()

            if ext_lower == ".gif" and original_format == "GIF":
                return raw_bytes, "gif"

            img = ImageOps.exif_transpose(opened)

            if max(img.size) > max_edge:
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

            has_alpha = img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            )

            if has_alpha:
                out = BytesIO()
                img.save(out, format="PNG", optimize=True)
                return out.getvalue(), "png"

            if ext_lower == ".png":
                out = BytesIO()
                img.save(out, format="PNG", optimize=True)
                png_bytes = out.getvalue()
                if len(png_bytes) <= _PNG_KEEP_LIMIT_BYTES:
                    return png_bytes, "png"

            rgb_img = img if img.mode == "RGB" else img.convert("RGB")
            out = BytesIO()
            rgb_img.save(out, format="JPEG", quality=85, optimize=True)
            return out.getvalue(), "jpg"
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("画像ファイルとして読み込めませんでした。") from exc


def build_upload_image_path(
    ext: str,
    now_jst: datetime | None = None,
    rand_hex: str | None = None,
) -> str:
    """mobile-uploads ブランチ内のユニークな画像パスを生成する。"""
    clean_ext = ext.strip().lstrip(".").lower() or "jpg"
    if now_jst is None:
        ts = datetime.now(_JST)
    elif now_jst.tzinfo is None:
        ts = now_jst.replace(tzinfo=_JST)
    else:
        ts = now_jst.astimezone(_JST)

    token = rand_hex if rand_hex is not None else secrets.token_hex(2)
    return f"images/{ts.strftime('%Y-%m-%d_%H%M%S')}_{token}.{clean_ext}"
