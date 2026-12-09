"""Turn the many ways Japanese documents write dates, money and IDs into one clean format.

LLM output is never trusted as-is: every value goes through these functions, so
"令和8年11月30日", "2026/11/30" and "２０２６年１１月３０日" all become "2026-11-30".
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

# Japanese era name -> first Gregorian year of that era
ERAS = {"令和": 2019, "平成": 1989, "昭和": 1926, "R": 2019, "H": 1989, "S": 1926}


def nfkc(text: str) -> str:
    """Full-width -> half-width (２０２６ -> 2026, ￥ -> ¥, Ｔ -> T)."""
    return unicodedata.normalize("NFKC", text)


def normalize_date(value) -> str | None:
    if value is None:
        return None
    s = nfkc(str(value)).strip().replace(" ", "")
    if not s:
        return None
    s = s.replace("元年", "1年")
    m = re.search(r"(令和|平成|昭和|[RHS])\.?(\d{1,2})[年./-](\d{1,2})[月./-](\d{1,2})日?", s)
    if m:
        year = ERAS[m.group(1)] + int(m.group(2)) - 1
        return _iso(year, int(m.group(3)), int(m.group(4)))
    m = re.search(r"(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?", s)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def normalize_amount(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(value))
    s = nfkc(str(value))
    s = re.sub(r"[¥\\円,，\s]|税込|税抜|\(.*?\)|-$", "", s)
    m = re.search(r"-?\d+(\.\d+)?", s)
    return int(round(float(m.group()))) if m else None


def normalize_registration(value) -> str | None:
    if value is None:
        return None
    s = nfkc(str(value)).upper()
    digits = re.sub(r"\D", "", s)
    return f"T{digits}" if len(digits) == 13 else None


def corporate_check_digit(base12: str) -> int:
    """Check digit of a Japanese 法人番号 (13 digits = check digit + 12-digit base).

    Q = 9 - (sum(P_n * Q_n) mod 9), P_n = n-th digit from the right, Q_n = 1 (odd n) / 2 (even n).
    """
    total = sum(int(d) * (1 if n % 2 else 2) for n, d in enumerate(reversed(base12), start=1))
    return 9 - (total % 9)


def registration_check_ok(reg: str) -> bool:
    digits = reg[1:]
    return corporate_check_digit(digits[1:]) == int(digits[0])


def normalize_company(value) -> str | None:
    if value is None:
        return None
    s = nfkc(str(value)).strip()
    s = re.sub(r"\s*(御中|様|殿)$", "", s).strip()
    return s or None


def normalize_doc_type(value) -> str | None:
    if value is None:
        return None
    s = nfkc(str(value))
    for t in ("請求書", "見積書", "納品書", "領収書"):
        if t in s:
            return t
    return s.strip() or None


def normalize_text(value) -> str | None:
    if value is None:
        return None
    s = nfkc(str(value)).strip()
    return s or None


NORMALIZERS = {
    "document_type": normalize_doc_type,
    "document_number": normalize_text,
    "issue_date": normalize_date,
    "due_date": normalize_date,
    "vendor_name": normalize_company,
    "registration_number": normalize_registration,
    "customer_name": normalize_company,
    "subtotal": normalize_amount,
    "tax": normalize_amount,
    "total": normalize_amount,
}


def normalize_fields(raw: dict) -> dict:
    out = {}
    for name, fn in NORMALIZERS.items():
        v = raw.get(name)
        if isinstance(v, str) and v.strip().lower() in ("", "null", "none", "n/a", "不明"):
            v = None
        out[name] = fn(v)
    return out
