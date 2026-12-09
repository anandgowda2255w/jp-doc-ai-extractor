"""Field extraction: OCR text -> structured fields.

Three modes, so their accuracy can be compared in the evaluation:
* rules  : regular expressions only (fast baseline, no AI)
* llm    : the LLM calls a `save_document_fields` tool with the values it found
* hybrid : LLM first; any field it missed is filled from the rules
"""
from __future__ import annotations

import json
import re
import time

from . import llm
from .normalize import nfkc, normalize_fields
from .schema import FIELDS, DocumentFields, ExtractionResult
from .validate import validate

SYSTEM_PROMPT = """あなたは日本の業務文書（請求書・見積書・納品書）からデータを抽出するアシスタントです。
OCRで読み取ったテキストが与えられます。OCRの誤読（例：0とO、1とl）に注意してください。
必ず save_document_fields ツールを1回だけ呼び出して結果を保存してください。
ルール:
- 文書に書かれていない項目は含めないこと（推測しない）
- 日付は YYYY-MM-DD 形式（和暦は西暦に変換。令和1年=2019年）
- 金額は円単位の整数（カンマ・¥・円は除く）
- subtotal は税抜の小計、tax は消費税額、total は税込の合計金額
- customer_name は宛先（「御中」「様」の付いた会社）、vendor_name は発行元の会社
- registration_number は「T」で始まる13桁の登録番号
"""

_PROPS = {
    "document_type": ("string", "書類種別: 請求書 / 見積書 / 納品書"),
    "document_number": ("string", "書類番号（請求書番号・見積番号など）"),
    "issue_date": ("string", "発行日 YYYY-MM-DD"),
    "due_date": ("string", "支払期限または有効期限 YYYY-MM-DD"),
    "vendor_name": ("string", "発行元の会社名"),
    "registration_number": ("string", "登録番号 T+13桁"),
    "customer_name": ("string", "宛先の会社名"),
    "subtotal": ("integer", "小計（税抜, 円）"),
    "tax": ("integer", "消費税額（円）"),
    "total": ("integer", "合計金額（税込, 円）"),
}

SAVE_TOOL = {
    "type": "function",
    "function": {
        "name": "save_document_fields",
        "description": "文書から抽出した項目を保存する",
        "parameters": {
            "type": "object",
            "properties": {k: {"type": t, "description": d} for k, (t, d) in _PROPS.items()},
            "required": [],
        },
    },
}

MAX_CHARS = 6000

# ---------------------------------------------------------------- rules baseline
_DATE = r"((?:令和|平成|R)\s*\d{1,2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|\d{4}\s*[年/.\-]\s*\d{1,2}\s*[月/.\-]\s*\d{1,2}\s*日?)"
_AMOUNT = r"[¥\\]?\s*(\d{1,3}(?:[,，]\d{3})+|\d{3,})"
_COMPANY = re.compile(r"(株式会社|有限会社|合同会社|\(株\)|㈱)")


def _line_amount(text: str, keywords: list[str], exclude: list[str] = ()) -> str | None:
    """Amount on the line with the keyword; if that line has none, the next line (table layouts)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if any(k in line for k in keywords) and not any(x in line for x in exclude):
            label_free = re.sub(r"[（(]\s*\d+\s*%\s*[)）]", "", line)  # drop "（10%）"
            nums = re.findall(_AMOUNT, label_free)
            if not nums and i + 1 < len(lines):
                nums = re.findall(_AMOUNT, lines[i + 1])
            if nums:
                return nums[-1]
    return None


def extract_rules(text: str) -> dict:
    t = nfkc(text)
    out: dict = {}
    m = re.search(r"(請求書|見積書|納品書|領収書)", t)
    out["document_type"] = m.group(1) if m else None
    m = re.search(r"(?:請求書番号|見積番号|見積書番号|納品書番号|伝票番号|書類番号|No\.?)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-]{2,})", t)
    out["document_number"] = m.group(1) if m else None
    m = re.search(r"(?:発行日|請求日|見積日|納品日|日付)\s*[:：]?\s*" + _DATE, t)
    out["issue_date"] = m.group(1) if m else None
    m = re.search(r"(?:お支払期限|支払期限|支払期日|お支払い期限|有効期限)\s*[:：]?\s*" + _DATE, t)
    out["due_date"] = m.group(1) if m else None
    m = re.search(r"T\s?\d(?:[\s\-]?\d){12}", t)
    out["registration_number"] = m.group(0) if m else None

    customer, vendor = None, None
    for line in t.splitlines():
        m = re.search(r"^\s*(.+?)\s*(御中|様)(.*)$", line)
        if m and _COMPANY.search(m.group(1)):
            customer = m.group(1)
            rest = m.group(3).strip()  # OCR often joins the vendor onto the same line
            if _COMPANY.search(rest):
                vendor = rest
            break
    out["customer_name"] = customer
    if vendor is None:
        for line in t.splitlines():
            s = line.strip()
            if _COMPANY.search(s) and "御中" not in s and len(s) <= 40 and (customer is None or customer not in s):
                vendor = re.sub(r"^(発行元|請求元)\s*[:：]?\s*", "", s)
                break
    out["vendor_name"] = vendor
    out["subtotal"] = _line_amount(t, ["小計"])
    out["tax"] = _line_amount(t, ["消費税"])
    out["total"] = _line_amount(t, ["ご請求金額", "合計金額", "御見積金額", "お見積金額", "合計", "総額"], ["小計"])
    return out


# ---------------------------------------------------------------- LLM
def extract_llm(text: str) -> tuple[dict, str]:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "次のOCRテキストから項目を抽出してください。\n\n" + text[:MAX_CHARS]},
    ]
    msg = llm.chat(messages, tools=[SAVE_TOOL])
    for call in msg.get("tool_calls") or []:
        fn = call.get("function", {})
        if fn.get("name") == "save_document_fields":
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            return args, f"llm-tool({msg['provider']})"
    # Model answered in text instead of calling the tool: ask again in strict JSON mode.
    messages[-1]["content"] += "\n\n次のキーを持つJSONオブジェクトのみを出力してください（不明な項目は null）: " + ", ".join(FIELDS)
    msg = llm.chat(messages, json_mode=True)
    return json.loads(msg.get("content") or "{}"), f"llm-json({msg['provider']})"


def extract(text: str, mode: str = "hybrid") -> ExtractionResult:
    start = time.perf_counter()
    rules = normalize_fields(extract_rules(text))
    if mode == "rules":
        fields, method = rules, "rules"
    else:
        raw, method = extract_llm(text)
        fields = normalize_fields(raw)
        if mode == "hybrid":
            filled = [k for k in FIELDS if fields.get(k) is None and rules.get(k) is not None]
            for k in filled:
                fields[k] = rules[k]
            if filled:
                method += "+rules"
    doc = DocumentFields(**fields)
    return ExtractionResult(fields=doc, issues=validate(doc), method=method,
                            seconds=round(time.perf_counter() - start, 2))
