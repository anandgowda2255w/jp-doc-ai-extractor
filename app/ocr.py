"""Read text from PDFs and images.

* Digital PDF  -> use its embedded text layer (fast, exact).
* Scanned PDF / photo -> render to an image, clean it up, run Tesseract (jpn+eng).
"""

from __future__ import annotations

import io
from pathlib import Path
import os
import re
from dataclasses import dataclass

import pymupdf as fitz
import pytesseract
from PIL import Image, ImageFilter, ImageOps

from . import config

pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
# Point Tesseract at the project's tessdata (jpn.traineddata). An env var avoids Windows quoting issues.
if (config.TESSDATA_DIR / "jpn.traineddata").exists():
    os.environ["TESSDATA_PREFIX"] = str(config.TESSDATA_DIR)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
_CJK = r"　-ヿ㐀-鿿＀-￯"


# A page can declare any size, and rendering one allocates memory for every pixel
MAX_PIXELS = 24_000_000
MAX_CHARS = 200_000


@dataclass
class OCRResult:
    text: str
    pages: int
    source: str  # "text-layer" | "ocr"
    confidence: (
        float | None
    )  # mean Tesseract word confidence (0-100), None for text layer
    lines: list | None = None


def clean_japanese(text: str) -> str:
    """Tesseract puts spaces between Japanese characters: 請 求 書 -> 請求書."""
    text = re.sub(rf"(?<=[{_CJK}])[ \t]+(?=[{_CJK}])", "", text)
    text = re.sub(rf"(?<=[{_CJK}])[ \t]+(?=[0-9¥￥])", " ", text)
    # Thousand separators misread by OCR: "550, 300" -> "550,300", "91.800" -> "91,800" (yen has no decimals)
    text = re.sub(r"(?<=\d)[,，]\s+(?=\d{3}(?!\d))", ",", text)
    text = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", ",", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def preprocess(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("L")
    if img.width < 1600:  # small photos: upscale so characters are big enough
        scale = 1600 / img.width
        img = img.resize(
            (int(img.width * scale), int(img.height * scale)), Image.LANCZOS
        )
    img = ImageOps.autocontrast(img)
    return img.filter(ImageFilter.MedianFilter(3))


def group(words, page, width, height):
    rows = []
    for x, y, r, b, text, conf in sorted(words, key=lambda a: (a[1] + a[3], a[0])):
        mid = (y + b) / 2
        if not rows or abs(mid - rows[-1][0]) > max(2, (b - y) * 0.6):
            rows.append((mid, []))
        rows[-1][1].append((x, y, r, b, text, conf))
    lines = []
    for _, row in rows:
        x, y, r, b, t, c = zip(*sorted(row))
        lines.append(
            dict(
                page=page,
                box=[min(x) / width, min(y) / height, max(r) / width, max(b) / height],
                text=clean_japanese(" ".join(t)),
                score=round(sum(c) / len(c)),
            )
        )
    return lines


def read_image(image, page, psm):
    if image.width * image.height > MAX_PIXELS or image.height / image.width > 9:
        raise ValueError("Image dimensions exceed limit")
    if config.OCR_ENGINE == "paddle" and psm == 6:
        from .paddle import recognize

        try:
            if words := recognize(image):
                return group(words, page, *image.size)
        except Exception:
            if os.getenv("STRICT_OCR") == "1":
                raise
            import logging

            logging.getLogger(__name__).warning("Paddle unavailable, using Tesseract")
    img = preprocess(image)
    data = pytesseract.image_to_data(
        img,
        lang=config.OCR_LANG,
        config=f"--psm {psm}",
        timeout=35,
        output_type=pytesseract.Output.DICT,
    )
    words = []
    for i, t in enumerate(data["text"]):
        if t.strip():
            x, y, w, h, c = [
                data[k][i] for k in ("left", "top", "width", "height", "conf")
            ]
            words.append((x, y, x + w, y + h, t, float(c)))
    return group(words, page, *img.size)


def extract_text(content, filename, psm=6):
    texts, lines, sources = [], [], set()
    if filename.lower().endswith(".pdf"):
        with fitz.open(stream=content, filetype="pdf") as doc:
            if not 1 <= len(doc) <= 12:
                raise ValueError("Expected 1–12 pages")
            for page in doc:
                raw = page.get_text()
                if len(raw) > MAX_CHARS:
                    raise ValueError("Page has too much text")
                if len("".join(raw.split())) >= 20 or (
                    raw.strip() and not page.get_images()
                ):
                    words = [(*w[:5], 100) for w in page.get_text("words")]
                    part = group(
                        words, page.number + 1, page.rect.width, page.rect.height
                    )
                    texts.append(clean_japanese(raw))
                    sources.add("text-layer")
                else:
                    if page.rect.get_area() * (config.OCR_DPI / 72) ** 2 > MAX_PIXELS:
                        raise ValueError("Page too large")
                    pix = page.get_pixmap(dpi=config.OCR_DPI, colorspace=fitz.csGRAY)
                    part = read_image(
                        Image.frombytes("L", (pix.width, pix.height), pix.samples),
                        page.number + 1,
                        psm,
                    )
                    texts.append("\n".join(l["text"] for l in part))
                    sources.add("ocr")
                lines.extend(part)
    elif Path(filename).suffix.lower() in IMAGE_EXT:
        image = Image.open(io.BytesIO(content))
        # Reading only the first page would silently drop the rest
        if getattr(image, "n_frames", 1) > 1:
            raise ValueError("Multi-page images are not supported. Use PDF")
        lines = read_image(image, 1, psm)
        texts.append("\n".join(l["text"] for l in lines))
        sources.add("ocr")
    else:
        raise ValueError("Unsupported file")
    scores = [l["score"] for l in lines if l["score"] < 100]
    return OCRResult(
        "\n".join(texts),
        len(texts),
        next(iter(sources)) if len(sources) == 1 else "mixed",
        sum(scores) / len(scores) if scores else None,
        lines,
    )


def render_preview(content, filename, dpi=110, page=1):
    if filename.lower().endswith(".pdf"):
        with fitz.open(stream=content, filetype="pdf") as doc:
            sheet = doc[page - 1]
            fits = 72 * (MAX_PIXELS / max(sheet.rect.get_area(), 1)) ** 0.5
            return sheet.get_pixmap(dpi=max(1, int(min(dpi, fits)))).tobytes("png")
    buf = io.BytesIO()
    ImageOps.exif_transpose(Image.open(io.BytesIO(content))).convert("RGB").save(
        buf, "PNG"
    )
    return buf.getvalue()
