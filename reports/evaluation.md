# Evaluation report

Documents per set: 30 synthetic Japanese business documents (請求書・見積書・納品書) with known correct values.

* **pdf**: digital PDFs (text layer)
* **scan**: the same documents rasterised, rotated, blurred, noised and JPEG-compressed, read with Tesseract OCR

## Overall

| Set | Mode | Field accuracy | Documents 100% correct |
|---|---|---|---|
| pdf | rules | 100.0% | 100.0% |
| pdf | llm | 100.0% | 100.0% |
| pdf | hybrid | 100.0% | 100.0% |
| scan | rules | 88.3% | 36.7% |
| scan | llm | 95.3% | 63.3% |
| scan | hybrid | 95.3% | 63.3% |

## Per field: pdf

| Field | rules | llm | hybrid |
|---|---|---|---|
| 書類種別 (document_type) | 100% | 100% | 100% |
| 書類番号 (document_number) | 100% | 100% | 100% |
| 発行日 (issue_date) | 100% | 100% | 100% |
| 支払期限 (due_date) | 100% | 100% | 100% |
| 発行元 (vendor_name) | 100% | 100% | 100% |
| 登録番号 (registration_number) | 100% | 100% | 100% |
| 宛先 (customer_name) | 100% | 100% | 100% |
| 小計 (subtotal) | 100% | 100% | 100% |
| 消費税 (tax) | 100% | 100% | 100% |
| 合計金額 (total) | 100% | 100% | 100% |

## Per field: scan

| Field | rules | llm | hybrid |
|---|---|---|---|
| 書類種別 (document_type) | 100% | 100% | 100% |
| 書類番号 (document_number) | 77% | 87% | 87% |
| 発行日 (issue_date) | 87% | 97% | 97% |
| 支払期限 (due_date) | 77% | 97% | 97% |
| 発行元 (vendor_name) | 93% | 90% | 90% |
| 登録番号 (registration_number) | 83% | 83% | 83% |
| 宛先 (customer_name) | 100% | 100% | 100% |
| 小計 (subtotal) | 100% | 100% | 100% |
| 消費税 (tax) | 70% | 100% | 100% |
| 合計金額 (total) | 97% | 100% | 100% |

## Speed (average seconds per document)

| Set | OCR | LLM |
|---|---|---|
| pdf | 0.01 | 4.28 |
| scan | 2.74 | 2.36 |

LLM calls by method/provider: llm-tool(groq): 60

## Typical errors

* scan/hybrid doc_002 document_number: got `!NV-202611-687`, expected `INV-202611-687`
* scan/hybrid doc_002 due_date: got `None`, expected `2026-12-31`
* scan/hybrid doc_003 registration_number: got `None`, expected `T3122691669784`
* scan/hybrid doc_012 registration_number: got `None`, expected `T2016328708317`
* scan/hybrid doc_013 vendor_name: got `LADTAT DARE`, expected `北斗ロジスティクス株式会社`
* scan/hybrid doc_014 document_number: got `NV-202608-638`, expected `INV-202608-638`
* scan/hybrid doc_015 document_number: got `BBS DN-202610-130`, expected `DN-202610-130`
* scan/hybrid doc_017 registration_number: got `None`, expected `T3377701436349`
