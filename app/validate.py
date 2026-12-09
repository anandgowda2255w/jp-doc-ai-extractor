"""Business-rule checks. These flag values a human reviewer should look at."""
from __future__ import annotations

from .normalize import registration_check_ok
from .schema import DocumentFields, Issue

REQUIRED = ["document_type", "issue_date", "vendor_name", "total"]


def validate(f: DocumentFields) -> list[Issue]:
    issues: list[Issue] = []
    for name in REQUIRED:
        if getattr(f, name) in (None, ""):
            issues.append(Issue(field=name, level="error", message="必須項目が読み取れませんでした"))

    if f.subtotal is not None and f.tax is not None and f.total is not None:
        if f.subtotal + f.tax != f.total:
            issues.append(Issue(field="total", level="error",
                                message=f"小計 {f.subtotal:,} + 消費税 {f.tax:,} ≠ 合計 {f.total:,}"))
    if f.subtotal and f.tax is not None:
        rate = f.tax / f.subtotal
        if not (abs(rate - 0.10) < 0.005 or abs(rate - 0.08) < 0.005):
            issues.append(Issue(field="tax", level="warning",
                                message=f"税率が10%・8%と一致しません（{rate:.1%}）"))

    if f.issue_date and f.due_date and f.due_date < f.issue_date:
        issues.append(Issue(field="due_date", level="error", message="支払期限が発行日より前です"))

    if f.document_type == "請求書" and not f.registration_number:
        issues.append(Issue(field="registration_number", level="warning",
                            message="適格請求書（インボイス）の登録番号がありません"))
    if f.registration_number and not registration_check_ok(f.registration_number):
        issues.append(Issue(field="registration_number", level="warning",
                            message="登録番号のチェックデジットが一致しません（OCR誤読の可能性）"))
    return issues
