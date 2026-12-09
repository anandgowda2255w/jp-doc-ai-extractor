import pytest

from app.normalize import (corporate_check_digit, normalize_amount, normalize_company, normalize_date,
                           normalize_registration, registration_check_ok)
from app.schema import DocumentFields
from app.validate import validate


@pytest.mark.parametrize("raw, expected", [
    ("2026年11月30日", "2026-11-30"),
    ("２０２６年１１月３０日", "2026-11-30"),
    ("令和8年11月30日", "2026-11-30"),
    ("令和元年5月1日", "2019-05-01"),
    ("R8.4.1", "2026-04-01"),
    ("2026/11/30", "2026-11-30"),
    ("2026-02-30", None),          # impossible date is rejected, not guessed
    ("来月末", None),
])
def test_dates(raw, expected):
    assert normalize_date(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("¥605,330-（税込）", 605330), ("605,330円", 605330), ("￥１２，０００", 12000), (55030, 55030), ("なし", None),
])
def test_amounts(raw, expected):
    assert normalize_amount(raw) == expected


def test_registration_number_and_check_digit():
    base = "123456789012"
    reg = f"T{corporate_check_digit(base)}{base}"
    assert normalize_registration(reg.replace("T", "Ｔ").replace("1", "1 ", 1)) == reg
    assert registration_check_ok(reg)
    wrong = reg[:-1] + str((int(reg[-1]) + 1) % 10)
    assert not registration_check_ok(wrong)
    assert normalize_registration("T123") is None


def test_company_suffix_removed():
    assert normalize_company("株式会社さくら商事 御中") == "株式会社さくら商事"


def test_validation_catches_arithmetic_and_dates():
    f = DocumentFields(document_type="請求書", issue_date="2026-11-30", due_date="2026-11-01",
                       vendor_name="A株式会社", subtotal=1000, tax=100, total=1200)
    messages = {i.field: i.level for i in validate(f)}
    assert messages["total"] == "error"            # 1000 + 100 != 1200
    assert messages["due_date"] == "error"         # due before issue
    assert messages["registration_number"] == "warning"  # invoice without 登録番号


def test_validation_clean_document():
    base = "987654321098"
    f = DocumentFields(document_type="見積書", issue_date="2026-11-01", due_date="2026-12-01",
                       vendor_name="A株式会社", registration_number=f"T{corporate_check_digit(base)}{base}",
                       subtotal=1000, tax=100, total=1100)
    assert validate(f) == []
