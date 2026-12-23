"""The fields we extract from Japanese business documents (請求書・見積書・納品書)."""
from __future__ import annotations

from pydantic import BaseModel, Field

FIELD_LABELS: dict[str, str] = {
    "document_type": "書類種別",
    "document_number": "書類番号",
    "issue_date": "発行日",
    "due_date": "支払期限",
    "vendor_name": "発行元",
    "registration_number": "登録番号",
    "customer_name": "宛先",
    "subtotal": "小計",
    "tax": "消費税",
    "total": "合計金額",
}

FIELDS = list(FIELD_LABELS)


class DocumentFields(BaseModel):
    document_type: str | None = Field(None, description="請求書 / 見積書 / 納品書")
    document_number: str | None = Field(None, description="請求書番号などの書類番号")
    issue_date: str | None = Field(None, description="発行日 (YYYY-MM-DD)")
    due_date: str | None = Field(None, description="支払期限・有効期限 (YYYY-MM-DD)")
    vendor_name: str | None = Field(None, description="発行元の会社名")
    registration_number: str | None = Field(None, description="適格請求書発行事業者の登録番号 (T + 13桁)")
    customer_name: str | None = Field(None, description="宛先の会社名（御中・様を除く）")
    subtotal: int | None = Field(None, description="小計（税抜, 円）")
    tax: int | None = Field(None, description="消費税額（円）")
    total: int | None = Field(None, description="合計金額（税込, 円）")


class Issue(BaseModel):
    field: str
    level: str  # "error" | "warning" | "confirm" (approval needs an explicit yes)
    message: str


class ExtractionResult(BaseModel):
    fields: DocumentFields
    issues: list[Issue] = []
    method: str = "llm"  # "llm-tool" | "llm-json" | "rules"
    seconds: float = 0.0
