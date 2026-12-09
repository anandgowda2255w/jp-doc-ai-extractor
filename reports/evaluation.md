# Evaluation report

Documents per set: 30 synthetic Japanese business documents (請求書・見積書・納品書) with known correct values.

* **pdf**: digital PDFs (text layer)
* **scan**: the same documents rasterised, rotated, blurred, noised and JPEG-compressed, read with Tesseract OCR

## Overall

| Set | Mode | Field accuracy | Documents 100% correct |
|---|---|---|---|
| pdf | rules | 100.0% | 100.0% |
| scan | rules | 88.3% | 36.7% |

## Per field: pdf

| Field | rules |
|---|---|
| 書類種別 (document_type) | 100% |
| 書類番号 (document_number) | 100% |
| 発行日 (issue_date) | 100% |
| 支払期限 (due_date) | 100% |
| 発行元 (vendor_name) | 100% |
| 登録番号 (registration_number) | 100% |
| 宛先 (customer_name) | 100% |
| 小計 (subtotal) | 100% |
| 消費税 (tax) | 100% |
| 合計金額 (total) | 100% |

## Per field: scan

| Field | rules |
|---|---|
| 書類種別 (document_type) | 100% |
| 書類番号 (document_number) | 77% |
| 発行日 (issue_date) | 87% |
| 支払期限 (due_date) | 77% |
| 発行元 (vendor_name) | 93% |
| 登録番号 (registration_number) | 83% |
| 宛先 (customer_name) | 100% |
| 小計 (subtotal) | 100% |
| 消費税 (tax) | 70% |
| 合計金額 (total) | 97% |

## Speed (average seconds per document)

| Set | OCR | LLM |
|---|---|---|
| pdf | 0.01 | - |
| scan | 3.28 | - |

## Typical errors

* scan/rules doc_001 document_number: got `None`, expected `QT-202610-460`
* scan/rules doc_001 issue_date: got `None`, expected `2026-10-07`
* scan/rules doc_001 due_date: got `None`, expected `2026-11-06`
* scan/rules doc_001 tax: got `None`, expected `7010`
* scan/rules doc_002 document_number: got `None`, expected `INV-202611-687`
* scan/rules doc_002 due_date: got `None`, expected `2026-12-31`
* scan/rules doc_002 tax: got `None`, expected `55030`
* scan/rules doc_003 registration_number: got `None`, expected `T3122691669784`
