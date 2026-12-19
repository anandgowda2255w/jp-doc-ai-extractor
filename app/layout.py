"""Extract table rows and attach normalized page evidence."""

import re
from pydantic import BaseModel, Field
from .normalize import nfkc, normalize_date
from .schema import Issue


class Item(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    quantity: int = Field(gt=0)
    unit_price: int = Field(ge=0)
    amount: int = Field(ge=0)
    tax_rate: int | None = Field(None, ge=0, le=100)


def items(lines):
    rows = []
    evidence = []
    table = False
    for line in lines:
        s = nfkc(line["text"])
        if "品名" in s or "数量" in s:
            table = True
            continue
        if re.search("小計|合計|消費税", s):
            table = False
        if not table:
            continue
        m = re.fullmatch(
            r"(.+?)\s+([1-9]\d*)\s+([\d,]+)\s+([\d,]+)(?:\s+(\d{1,2})\s*%)?", s
        )
        if m:
            name, q, p, a, t = m.groups()
            try:
                row = Item(
                    description=name,
                    quantity=q,
                    unit_price=p.replace(",", ""),
                    amount=a.replace(",", ""),
                    tax_rate=t,
                )
            except ValueError:
                continue
            rows.append(row.model_dump())
            evidence.append(line)
    return rows, evidence


def check(rows, subtotal, tax):
    out = []

    def flag(msg, level="error"):
        out.append(Issue(field="items", level=level, message=msg))

    if not rows:
        flag("明細なし・原本を確認してください", "warning")
    for i, r in enumerate(rows):
        if r["quantity"] * r["unit_price"] != r["amount"]:
            flag(f"{i + 1}行目の金額が不一致")
        if r in rows[:i]:
            flag("重複する明細を確認してください", "warning")
    if rows and subtotal is not None and sum(r["amount"] for r in rows) != subtotal:
        flag("明細合計と小計が不一致")
    if rows and tax is not None and all(r["tax_rate"] is not None for r in rows):
        expected = sum(
            sum(r["amount"] for r in rows if r["tax_rate"] == rate) * rate // 100
            for rate in {r["tax_rate"] for r in rows}
        )
        if abs(expected - tax) > 1:
            flag("税額を確認してください")
    return out


def evidence(result, lines):
    def compact(s):
        return re.sub(r"[,\s]", "", nfkc(str(s)))

    out = {}
    for k, v in result.fields.model_dump().items():
        if v is None:
            continue
        for line in lines:
            s = line["text"]
            if compact(v) in compact(s) or (
                k.endswith("date") and normalize_date(s) == v
            ):
                score = min(
                    line["score"],
                    40 if any(i.field == k for i in result.issues) else 100,
                )
                out[k] = {**line, "score": score}
                break
    return out
