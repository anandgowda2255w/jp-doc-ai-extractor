"""Read text from PDFs and images.

* Digital PDF  -> use its embedded text layer (fast, exact).
* Scanned PDF / photo -> render to an image, clean it up, run Tesseract (jpn+eng).
"""
from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass

import pymupdf as fitz
import pytesseract
from PIL import Image, ImageFilter, ImageOps

from . import config

pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
# Point Tesseract at the project's tessdata (jpn.traineddata). An env var avoids Windows quoting issues.
os.environ["TESSDATA_PREFIX"] = str(config.TESSDATA_DIR)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
_CJK = r"　-ヿ㐀-鿿＀-￯"


@dataclass
class OCRResult:
    text: str
    pages: int
    source: str          # "text-layer" | "ocr"
    confidence: float | None  # mean Tesseract word confidence (0-100), None for text layer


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
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = ImageOps.autocontrast(img)
    return img.filter(ImageFilter.MedianFilter(3))


def ocr_image(img: Image.Image) -> tuple[str, float | None]:
    img = preprocess(img)
    cfg = "--psm 6"  # assume a uniform block of text: works best for forms and invoices
    data = pytesseract.image_to_data(img, lang=config.OCR_LANG, config=cfg,
                                     output_type=pytesseract.Output.DICT)
    lines: dict[tuple, list[str]] = {}
    confs = []
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        c = float(data["conf"][i])
        if c >= 0:
            confs.append(c)
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    return clean_japanese(text), (sum(confs) / len(confs) if confs else None)


def extract_text(content: bytes, filename: str) -> OCRResult:
    name = filename.lower()
    if name.endswith(".pdf"):
        doc = fitz.open(stream=content, filetype="pdf")
        layer = "\n".join(page.get_text() for page in doc).strip()
        if len(re.sub(r"\s", "", layer)) >= 20:
            return OCRResult(clean_japanese(layer), doc.page_count, "text-layer", None)
        texts, confs = [], []
        for page in doc:
            pix = page.get_pixmap(dpi=config.OCR_DPI)
            t, c = ocr_image(Image.open(io.BytesIO(pix.tobytes("png"))))
            texts.append(t)
            if c is not None:
                confs.append(c)
        return OCRResult("\n\n".join(texts), doc.page_count, "ocr",
                         sum(confs) / len(confs) if confs else None)
    if any(name.endswith(ext) for ext in IMAGE_EXT):
        t, c = ocr_image(Image.open(io.BytesIO(content)))
        return OCRResult(t, 1, "ocr", c)
    raise ValueError(f"Unsupported file type: {filename}")


def render_preview(content: bytes, filename: str, dpi: int = 110) -> bytes:
    """PNG of the first page, for the review screen."""
    if filename.lower().endswith(".pdf"):
        doc = fitz.open(stream=content, filetype="pdf")
        return doc[0].get_pixmap(dpi=dpi).tobytes("png")
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(content))).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
