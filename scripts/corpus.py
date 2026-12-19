"""Deterministic fictional documents. Keep all derivatives of a source together."""

import hashlib, json, random
from pathlib import Path
from datetime import date, timedelta
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from PIL import Image, ImageFilter
import pymupdf as fitz
from scripts.generate_samples import make_doc, fmt_date

ROOT = Path("data/corpus")
LOCK = Path("reports/corpus.lock.json")
FONT = "HeiseiKakuGo-W5"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))
# width, title x, metadata x, table top, row pitch, totals x
LAYOUTS = [
    (595, 290, 320, 310, 26, 340),
    (595, 100, 35, 280, 30, 35),
    (595, 465, 315, 250, 19, 325),
    (595, 300, 80, 340, 36, 50),
    (595, 150, 280, 290, 27, 290),
    (595, 440, 50, 305, 32, 310),
    (540, 260, 240, 315, 24, 40),
    (620, 115, 355, 270, 38, 350),
    (405, 200, 40, 285, 25, 125),
    (650, 490, 360, 330, 33, 70),
]


def generate(i):
    rng = random.Random(73000 + i)
    layout = i % 8 if i < 160 else 8 + i % 2
    d = make_doc(rng, i)
    t = d["truth"]
    kind = ["請求書", "見積書", "納品書", "領収書", "請求書"][i % 5]
    issue = date.fromisoformat(t["issue_date"])
    due = issue + timedelta(days=30) if kind in ("請求書", "見積書") else None
    t.update(
        document_type=kind,
        document_number=f"JP-{i:03}-{rng.randrange(10000):04}",
        due_date=due.isoformat() if due else None,
    )
    rows = [
        dict(
            description=n,
            quantity=q,
            unit_price=p,
            amount=q * p,
            tax_rate=8 if layout == 4 and not j else 10,
        )
        for j, (n, q, p) in enumerate(d["items"])
    ]
    t["tax"] = sum(r["amount"] * r["tax_rate"] // 100 for r in rows)
    t["total"] = t["subtotal"] + t["tax"]
    w, title, x, top, pitch, sx = LAYOUTS[layout]
    path = ROOT / f"{i:03}.pdf"
    c = Canvas(str(path), pagesize=(w, 800), invariant=1)

    def label(x, y, s, size=11):
        c.setFont(FONT, size)
        c.drawString(x, 800 - y, str(s))

    label(25, 25, "SYNTHETIC / 架空データ", 9)
    label(title - 40, 65, kind, 21)
    label(x, 98, "書類番号: " + t["document_number"])
    label(x, 119, "発行日: " + fmt_date(issue, i % 3))
    label(32, 151, t["customer_name"] + " 御中")
    label(w - 255, 178, t["vendor_name"])
    label(w - 255, 198, "登録番号: " + t["registration_number"])
    if due:
        label(32, 225, "支払期限: " + fmt_date(due, i % 3))
    if layout in (5, 9):
        c.setStrokeColorRGB(0.8, 0, 0)
        c.circle(w - 44, 162, 19)
    boxes = []
    for j, r in enumerate(rows):
        if layout == 3 and j == 2:
            c.showPage()
            top = 70
        k = j - 2 if c.getPageNumber() == 2 else j
        xs = [26, w * 0.42, w * 0.54, w * 0.72, w * 0.9]
        if k == 0:
            for a, v in zip(xs, ["品名", "数量", "単価", "金額", "税率"]):
                label(a, top, v)
            c.line(22, 795 - top, w - 18, 795 - top)
        y = top + (k + 1) * pitch
        for a, v in zip(
            xs,
            [
                r["description"],
                r["quantity"],
                f"{r['unit_price']:,}",
                f"{r['amount']:,}",
                str(r["tax_rate"]) + "%",
            ],
        ):
            label(a, y, v, 10 if w > 420 else 8)
        boxes.append([c.getPageNumber(), 22, y - 12, w - 15, y + 3])
    for a, b in [("小計", "subtotal"), ("消費税", "tax"), ("合計金額", "total")]:
        y += 28
        label(sx, y, a)
        label(sx + 125, y, f"¥{t[b]:,}")
    c.save()
    pages = []
    with fitz.open(path) as pdf:
        for page in pdf:
            p = page.get_pixmap(dpi=144, colorspace=fitz.csGRAY)
            pages.append(Image.frombytes("L", (p.width, p.height), p.samples))
    im = Image.new("L", (pages[0].width, sum(p.height for p in pages)), 255)
    for j, p in enumerate(pages):
        im.paste(p, (0, j * pages[0].height))
    im.rotate(rng.uniform(-1, 1), fillcolor=255).filter(
        ImageFilter.GaussianBlur(0.6)
    ).save(path.with_suffix(".jpg"), quality=78)
    return dict(
        split="train" if i < 120 else "validation" if i < 160 else "test",
        layout=layout,
        fields=t,
        items=rows,
        boxes=boxes,
        sha256=[
            hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (path, path.with_suffix(".jpg"))
        ],
    )


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True, parents=True)
    records = [generate(i) for i in range(200)]
    raw = json.dumps(records, ensure_ascii=False, indent=1)
    if LOCK.exists() and LOCK.read_text() != raw:
        raise SystemExit("Corpus differs from lock. Check pinned versions.")
    LOCK.write_text(raw)
