"""Local OCR utilities for resume and job-description images."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from threading import Lock
from typing import Any

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError


MAX_IMAGE_PIXELS = 30_000_000
MIN_IMAGE_SIDE = 80
MAX_IMAGE_SIDE = 4_800


@dataclass(frozen=True)
class OcrResult:
    text: str
    line_count: int
    mean_confidence: float | None


_engine: Any | None = None
_engine_init_lock = Lock()
_engine_run_lock = Lock()


def _get_engine() -> Any:
    """Create one local RapidOCR engine lazily and reuse its loaded models."""
    global _engine
    if _engine is not None:
        return _engine
    with _engine_init_lock:
        if _engine is not None:
            return _engine
        try:
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise RuntimeError("OCR 组件尚未安装，请安装 rapidocr 和 onnxruntime 后重试。") from exc
        _engine = RapidOCR()
    return _engine


def _prepare_image(content: bytes) -> np.ndarray:
    try:
        with Image.open(BytesIO(content)) as source:
            width, height = source.size
            if width < MIN_IMAGE_SIDE or height < MIN_IMAGE_SIDE:
                raise ValueError("图片尺寸太小，请上传更清晰的截图或原图。")
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError("图片分辨率过大，请压缩到 3000 万像素以内后重试。")
            image = ImageOps.exif_transpose(source).convert("RGB")
            longest = max(image.size)
            if longest > MAX_IMAGE_SIDE:
                ratio = MAX_IMAGE_SIDE / longest
                image = image.resize(
                    (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
                    Image.Resampling.LANCZOS,
                )
            return np.asarray(image)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("无法读取这张图片，请换一张 JPG、PNG 或 WebP 图片。") from exc


def _result_parts(result: Any) -> tuple[list[str], list[float]]:
    """Support both current RapidOCR output objects and older tuple outputs."""
    if result is None:
        return [], []

    texts = getattr(result, "txts", None)
    scores = getattr(result, "scores", None)
    if texts is not None:
        clean_texts = [str(item).strip() for item in list(texts) if str(item).strip()]
        clean_scores = [float(item) for item in list(scores) if item is not None] if scores is not None else []
        return clean_texts, clean_scores

    raw = result[0] if isinstance(result, tuple) and result else result
    clean_texts: list[str] = []
    clean_scores: list[float] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            text = str(item[1]).strip()
            if not text:
                continue
            clean_texts.append(text)
            if len(item) > 2:
                try:
                    clean_scores.append(float(item[2]))
                except (TypeError, ValueError):
                    pass
    return clean_texts, clean_scores


def extract_image_text(content: bytes, *, engine: Any | None = None) -> OcrResult:
    """Recognize text locally while preserving one detected text box per line."""
    if not content:
        raise ValueError("上传的图片是空的。")
    image = _prepare_image(content)
    ocr_engine = engine or _get_engine()
    try:
        # RapidOCR/ONNX sessions are reused; serialize inference to keep the local
        # development server stable when two uploads arrive at the same time.
        if engine is None:
            with _engine_run_lock:
                raw_result = ocr_engine(image)
        else:
            raw_result = ocr_engine(image)
    except Exception as exc:
        raise RuntimeError("OCR 识别失败，请换一张更清晰的图片后重试。") from exc

    texts, scores = _result_parts(raw_result)
    if not texts:
        raise ValueError("没有识别到可用文字，请上传更清晰、方向正确的截图。")
    confidence = round(sum(scores) / len(scores), 3) if scores else None
    return OcrResult(text="\n".join(texts), line_count=len(texts), mean_confidence=confidence)
