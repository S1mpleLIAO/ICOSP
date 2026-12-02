"""Validation shared by private body source storage and Flash analysis."""
import csv
import io

from PIL import Image

from icosp.core.errors import ApiError


def image_type(content: bytes):
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP", "GIF"}:
                raise ValueError()
            if max(image.size) > 8192 or image.width * image.height > 16_000_000:
                raise ApiError(400, "ROBOTICS_DRAWING_SIZE", "图纸单边应在 8192 像素内，总像素应在 1600 万以内")
            mime = Image.MIME[image.format]
            image.verify()
        with Image.open(io.BytesIO(content)) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ApiError(400, "ROBOTICS_DRAWING", "请上传单帧设计图")
            image.load()
        return mime
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ApiError(400, "ROBOTICS_DRAWING", "请上传完整的 PNG、JPEG、WebP 或 GIF 图纸") from None


def sheet_text(content: bytes):
    try:
        source = content.decode("utf-8-sig")
        if any(ord(c) < 32 and c not in "\t\r\n" for c in source):
            raise ValueError()
        rows = [r for r in csv.reader(io.StringIO(source, newline=""), strict=True) if any(c.strip() for c in r)]
        if not (2 <= len(rows) <= 600 and 2 <= len(rows[0]) <= 40):
            raise ValueError()
        if any(len(r) > 40 or any(len(c) > 2048 for c in r) for r in rows):
            raise ValueError()
    except (csv.Error, ValueError):
        raise ApiError(400, "ROBOTICS_SHEET", "请上传含表头与数据行的 UTF-8 CSV 表，最多 600 行、40 列") from None
    return source


def filename(upload):
    name = (upload.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not (0 < len(name) <= 255 and name.isprintable()):
        raise ApiError(400, "ROBOTICS_FILENAME", "请使用有效的上传文件名")
    return name


def read_upload(upload, limit):
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "ROBOTICS_UPLOAD_SIZE", f"文件超过 {limit // 1024} KiB 限制")
    return data
