"""Validate the actual media bytes before accepting a video generation job."""
import hashlib
import io
import wave
from collections import Counter

from PIL import Image, UnidentifiedImageError

from icosp.core.errors import ApiError

MIB = 1024 * 1024
FAST_SIZES = {(1344,768): "768p横", (768,1344): "768p竖", (768,768): "768p(1:1)",
              (864,480): "480p横", (480,864): "480p竖", (480,480): "480p(1:1)"}


def require(valid, message):
    if not valid:
        raise ApiError(400, "VIDEO_INPUT", message)


def image_type(content):
    try:
        with Image.open(io.BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as image:
            require(max(image.size) <= 8192 and image.width * image.height <= 16_000_000,
                    "图片最长边限 8192 像素，每张最多 1600 万像素")
            require(not getattr(image, "is_animated", False), "请选择静态图片")
            image.load()
            return Image.MIME[image.format]
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ApiError(400, "VIDEO_IMAGE", "图片损坏或格式不受支持，请使用 PNG、JPEG 或 WebP") from exc


def audio_seconds(content):
    try:
        with wave.open(io.BytesIO(content)) as wav:
            channels, rate = wav.getnchannels(), wav.getframerate()
            require(channels in (1, 2) and 8000 <= rate <= 48000, "音频须为单或双声道、8–48 kHz PCM WAV")
            frames = wav.getnframes()
            require(0 < frames <= 15 * rate, "每段音频须在 15 秒以内")
            require(len(wav.readframes(frames)) == frames * channels * wav.getsampwidth(), "WAV 音频数据不完整")
            return frames / rate
    except (wave.Error, EOFError, ValueError) as exc:
        raise ApiError(400, "VIDEO_AUDIO", "请选择有效的 PCM WAV 音频") from exc


def prepare(body, mode, files):
    counts = Counter(role for role, _ in files)
    if mode == "reference":
        require(0 < len(files) and set(counts) <= {"reference_images", "reference_audio"}, "请添加参考图片或音频")
        require(counts["reference_images"] <= 9 and counts["reference_audio"] <= 3, "最多 9 张图片和 3 段音频")
        require(body.model != "seedance2.0" or counts["reference_images"], "Seedance 2.0 的参考音频须搭配图片")
    else:
        require(files and set(counts) <= {"first_image", "last_image"} and max(counts.values()) == 1,
                "请为首帧或尾帧各选择一张图片")
        if body.model.startswith("seedance"):
            require(counts["first_image"] and body.seed is None, "Seedance 关键帧须包含首帧并使用随机种子")
        if body.model == "video-fast":
            require((body.width, body.height) in FAST_SIZES, "极速版关键帧请选择预设分辨率")
    descriptors, contents = [], []
    image_bytes, seconds = 0, 0.0
    for role, upload in files:
        audio = role == "reference_audio"
        limit = (8 if audio else 12) * MIB
        require(upload.size is not None and 0 < upload.size <= limit, "音频单段限 8 MiB，图片单张限 12 MiB")
        if not audio:
            image_bytes += upload.size
            require(image_bytes <= 48 * MIB, "参考图片合计最多 48 MiB")
        content = upload.file.read(limit + 1)
        require(len(content) == upload.size, "素材长度不符，请重新选择")
        if audio:
            length = audio_seconds(content)
            if body.model == "seedance2.0":
                seconds += length
                require(length >= 2 and seconds <= 15, "Seedance 2.0 音频每段至少 2 秒，合计最多 15 秒")
            mime = "audio/wav"
        else:
            mime = image_type(content)
        descriptors.append(dict(role=role, mime=mime, sha256=hashlib.sha256(content).hexdigest()))
        contents.append(content)
    return descriptors, contents
