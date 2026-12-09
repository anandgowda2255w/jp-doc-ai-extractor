"""Generate synthetic Japanese business documents with known correct answers.

All companies, numbers and bank accounts are fictional.
Outputs:
  samples/pdf/doc_XXX.pdf    digital PDFs (have a text layer)
  samples/scan/doc_XXX.png   "scanned" versions: rasterised, rotated, noisy, blurred -> real OCR needed
  samples/ground_truth.json  the correct field values for every document

Usage: python scripts/generate_samples.py --count 30 --seed 42
"""
from __future__ import annotations

import argparse
import io
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.normalize import corporate_check_digit  # noqa: E402

OUT = ROOT / "samples"


def register_font() -> str:
    for path in ("C:/Windows/Fonts/msgothic.ttc", "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        if Path(path).exists():
            pdfmetrics.registerFont(TTFont("JP", path, subfontIndex=0))
            return "JP"
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
    return "HeiseiKakuGo-W5"


NAMES = ["さくら", "みなと", "あおば", "ひかり", "やまと", "東邦", "中央", "北斗", "若葉", "大和", "青空", "富士見"]
KINDS = ["商事", "システム", "工業", "ソリューションズ", "物産", "テクノ", "サービス", "電機", "精工", "ロジスティクス"]
ITEMS = [("システム保守費用（月額）", 30000, 180000), ("ノートPC", 80000, 220000), ("ソフトウェアライセンス", 5000, 60000),
         ("コンサルティング費用", 50000, 400000), ("部品 A-120", 200, 3000), ("ケーブル類一式", 1000, 12000),
         ("サーバー設定作業", 40000, 150000), ("出張費", 8000, 60000), ("データ入力作業", 20000, 90000),
         ("梱包資材", 500, 8000), ("精密加工部品", 3000, 45000), ("研修講師料", 60000, 250000)]
CITIES = ["東京都港区芝公園1-2-3", "大阪府大阪市北区梅田4-5-6", "愛知県名古屋市中区栄7-8-9",
          "福岡県福岡市博多区博多駅前2-3-4", "神奈川県横浜市西区みなとみらい5-6-7"]


def company(rng: random.Random, exclude: str | None = None) -> str:
    while True:
        base = rng.choice(NAMES) + rng.choice(KINDS)
        name = f"株式会社{base}" if rng.random() < 0.6 else f"{base}株式会社"
        if name != exclude:
            return name


def registration(rng: random.Random) -> str:
    base = "".join(str(rng.randint(0, 9)) for _ in range(12))
    return f"T{corporate_check_digit(base)}{base}"


def fmt_date(d: date, style: int) -> str:
    if style == 0:
        return f"{d.year}年{d.month}月{d.day}日"
    if style == 1:
        return f"令和{d.year - 2018}年{d.month}月{d.day}日"
    return f"{d.year}/{d.month:02d}/{d.day:02d}"


def make_doc(rng: random.Random, n: int) -> dict:
    dtype = rng.choices(["請求書", "見積書", "納品書"], weights=[6, 2, 2])[0]
    vendor = company(rng)
    customer = company(rng, exclude=vendor)
    issue = date(2026, 1, 1) + timedelta(days=rng.randint(0, 330))
    due = None
    if dtype == "請求書":
        due = (issue.replace(day=1) + timedelta(days=62)).replace(day=1) - timedelta(days=1)  # 翌月末
    elif dtype == "見積書":
        due = issue + timedelta(days=30)
    items = []
    for name, lo, hi in rng.sample(ITEMS, rng.randint(2, 5)):
        qty = rng.randint(1, 20) if hi < 20000 else rng.randint(1, 3)
        price = round(rng.randint(lo, hi), -2)
        items.append((name, qty, price))
    subtotal = sum(q * p for _, q, p in items)
    rate = 0.08 if rng.random() < 0.1 else 0.10
    tax = int(subtotal * rate)
    prefix = {"請求書": "INV", "見積書": "QT", "納品書": "DN"}[dtype]
    return {
        "id": f"doc_{n:03d}",
        "layout": rng.randint(0, 1),
        "date_style": rng.randint(0, 2),
        "items": items,
        "rate": rate,
        "address": rng.choice(CITIES),
        "bank": f"サンプル銀行 {rng.choice(['本店', '新宿支店', '梅田支店', '栄支店'])} 普通 {rng.randint(1000000, 9999999)}",
        "truth": {
            "document_type": dtype,
            "document_number": f"{prefix}-{issue.year}{issue.month:02d}-{rng.randint(1, 999):03d}",
            "issue_date": issue.isoformat(),
            "due_date": due.isoformat() if due else None,
            "vendor_name": vendor,
            "registration_number": registration(rng),
            "customer_name": customer,
            "subtotal": subtotal,
            "tax": tax,
            "total": subtotal + tax,
        },
    }


def draw(doc: dict, path: Path, font: str) -> None:
    t = doc["truth"]
    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    ds = doc["date_style"]
    num_label = {"請求書": "請求書番号", "見積書": "見積番号", "納品書": "納品書番号"}[t["document_type"]]
    date_label = {"請求書": "請求日", "見積書": "見積日", "納品書": "納品日"}[t["document_type"]]

    c.setFont(font, 22)
    if doc["layout"] == 0:
        c.drawCentredString(W / 2, H - 30 * mm, t["document_type"])
    else:
        c.drawString(20 * mm, H - 30 * mm, t["document_type"])
    c.setFont(font, 10)
    c.drawRightString(W - 20 * mm, H - 40 * mm, f"{num_label}: {t['document_number']}")
    c.drawRightString(W - 20 * mm, H - 46 * mm, f"{date_label}: {fmt_date(date.fromisoformat(t['issue_date']), ds)}")

    c.setFont(font, 13)
    c.drawString(20 * mm, H - 58 * mm, f"{t['customer_name']} 御中")
    c.line(20 * mm, H - 60 * mm, 100 * mm, H - 60 * mm)

    c.setFont(font, 10)
    x = W - 85 * mm
    c.drawString(x, H - 58 * mm, t["vendor_name"])
    c.drawString(x, H - 64 * mm, doc["address"])
    c.drawString(x, H - 70 * mm, f"登録番号: {t['registration_number']}")

    lead = {"請求書": "下記の通りご請求申し上げます。", "見積書": "下記の通りお見積り申し上げます。",
            "納品書": "下記の通り納品いたしました。"}[t["document_type"]]
    c.drawString(20 * mm, H - 78 * mm, lead)
    if t["document_type"] != "納品書":
        big = {"請求書": "ご請求金額", "見積書": "御見積金額"}[t["document_type"]]
        c.setFont(font, 14)
        c.drawString(20 * mm, H - 90 * mm, f"{big}  ¥{t['total']:,}-（税込）")
        c.setFont(font, 10)

    y = H - 105 * mm
    c.drawString(20 * mm, y, "品名")
    c.drawRightString(130 * mm, y, "数量")
    c.drawRightString(160 * mm, y, "単価")
    c.drawRightString(W - 20 * mm, y, "金額")
    c.line(20 * mm, y - 2 * mm, W - 20 * mm, y - 2 * mm)
    for name, qty, price in doc["items"]:
        y -= 8 * mm
        c.drawString(20 * mm, y, name)
        c.drawRightString(130 * mm, y, str(qty))
        c.drawRightString(160 * mm, y, f"{price:,}")
        c.drawRightString(W - 20 * mm, y, f"{qty * price:,}")
    y -= 4 * mm
    c.line(20 * mm, y, W - 20 * mm, y)
    rate = int(doc["rate"] * 100)
    for label, val in (("小計", t["subtotal"]), (f"消費税（{rate}%）", t["tax"]), ("合計金額", t["total"])):
        y -= 8 * mm
        c.drawString(120 * mm, y, label)
        c.drawRightString(W - 20 * mm, y, f"¥{val:,}")

    y -= 16 * mm
    if t["document_type"] == "請求書":
        c.drawString(20 * mm, y, f"お支払期限: {fmt_date(date.fromisoformat(t['due_date']), ds)}")
        c.drawString(20 * mm, y - 6 * mm, f"振込先: {doc['bank']}")
        c.drawString(20 * mm, y - 12 * mm, "※振込手数料は貴社にてご負担ください。")
    elif t["document_type"] == "見積書":
        c.drawString(20 * mm, y, f"有効期限: {fmt_date(date.fromisoformat(t['due_date']), ds)}")
        c.drawString(20 * mm, y - 6 * mm, "納期: ご発注後2週間")
    else:
        c.drawString(20 * mm, y, f"納品場所: {t['customer_name']} 本社 倉庫")
    c.showPage()
    c.save()


def scan(pdf_path: Path, png_path: Path, rng: random.Random) -> None:
    """Simulate a phone/scanner capture: lower resolution, slight rotation, blur, noise, JPEG."""
    page = fitz.open(pdf_path)[0]
    img = Image.open(io.BytesIO(page.get_pixmap(dpi=rng.choice([150, 200])).tobytes("png"))).convert("L")
    img = img.rotate(rng.uniform(-1.5, 1.5), expand=True, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.9)))
    noise = Image.effect_noise(img.size, rng.uniform(8, 20)).convert("L")
    img = Image.blend(img, noise, 0.08)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=rng.randint(55, 80))
    Image.open(buf).save(png_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    font = register_font()
    (OUT / "pdf").mkdir(parents=True, exist_ok=True)
    (OUT / "scan").mkdir(parents=True, exist_ok=True)
    truth = {}
    for n in range(1, args.count + 1):
        doc = make_doc(rng, n)
        pdf = OUT / "pdf" / f"{doc['id']}.pdf"
        draw(doc, pdf, font)
        scan(pdf, OUT / "scan" / f"{doc['id']}.png", rng)
        truth[doc["id"]] = doc["truth"]
    (OUT / "ground_truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"generated {len(truth)} documents in {OUT}")


if __name__ == "__main__":
    main()
