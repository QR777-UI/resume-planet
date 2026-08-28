"""Run one real, in-memory Chinese OCR smoke test."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.resume.ocr import extract_image_text


FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
)


def main() -> None:
    font_path = next((path for path in FONT_CANDIDATES if path.exists()), None)
    if font_path is None:
        raise RuntimeError("No Chinese test font found.")
    image = Image.new("RGB", (1500, 850), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(str(font_path), 54)
    body_font = ImageFont.truetype(str(font_path), 40)
    draw.text((90, 70), "张晓明  产品经理", fill="black", font=title_font)
    draw.text((90, 185), "联系方式：13800000000", fill="black", font=body_font)
    draw.text((90, 285), "项目经历", fill="black", font=title_font)
    draw.text((90, 395), "独立完成用户访谈与需求分析", fill="black", font=body_font)
    draw.text((90, 480), "输出产品方案并持续复盘", fill="black", font=body_font)
    artifact = ROOT / "tmp" / "ocr-qa" / "sample-jd.png"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    image.save(artifact)
    stream = BytesIO()
    image.save(stream, format="PNG")

    result = extract_image_text(stream.getvalue())
    print(result.text)
    print(f"lines={result.line_count}, confidence={result.mean_confidence}")
    print(f"artifact={artifact}")
    if "产品经理" not in result.text or "项目经历" not in result.text:
        raise AssertionError("Chinese OCR smoke test missed key text.")


if __name__ == "__main__":
    main()
