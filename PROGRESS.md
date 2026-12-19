# Project 1 checkpoint log
1. Baseline 834f717 passed 38 tests. Generated 200 synthetic documents, verified 400 hashes. Rebuild with python -m scripts.corpus on Python 3.12. The test layouts are withheld. Local branch only. Git and GitHub connector both denied write access (403).
2. Page OCR, coordinate grouping, Paddle optional backend, line items and arithmetic. 41 tests passed. Validation benchmarks running.
3. LangGraph and review UI, local egress policy, edit history and approved-only exports. 44 tests passed. npm run build passed.
GitHub connector reconnected and branch verified at 941b34d. Playwright exercised upload, review, approval, CSV. Staged CI for hosted validation. Research runs are separate from CI.
4. Saved raw OCR, locked test, vision and LoRA results. Fast Tesseract 316/400 validation fields. PP-OCRv6 80/80 on eight validation scans only. CPU SmolVLM pilot got 0/8 exact totals before and 1/8 after 16 adapter steps. Locked scans were 312/400 at 834f717 and 314/400 with graph recovery. Row F1 fell from .6475 to .6266 with retries. All documents still require review. Reproduce with scripts/stats.py and see README. No paid service used.
