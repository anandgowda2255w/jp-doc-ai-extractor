# Two-minute demo

**0:00–0:20 • Problem.** An invoice can have nine correct fields and a wrong total. Show the Accuracy tab and point out the difference between field accuracy and exact document matches. Both datasets are synthetic.

**0:20–0:45 • Extraction.** Choose ルールのみ on Upload. Click the PDF for doc_003. Open 確認する. This delivery note contains five items. The reader uses text coordinates directly when possible. Scans need OCR.

**0:45–1:10 • Review.** Focus the quantity for 精密加工部品. The highlighted row shows the source. Change the quantity from 1 to 2 without changing the amount. Click 承認. Point out the arithmetic error. The server independently blocks approval.

**1:10–1:30 • Recovery.** Restore 1, approve and download CSV. Open the attempt history. A clean PDF needs one pass. On a failed scan the graph can retry two alternative segmentations. A reviewer makes the final decision.

**1:30–1:50 • Search.** Search for 精密加工部品 in AIに質問. With no local model the app returns cited text excerpts. Follow the document reference to inspect the evidence.

**1:50–2:00 • Trade-off.** Explain why model predictions were measured on held-out examples and why the compact vision model stayed outside the payment workflow.

# Interview questions

1. **Why keep the PDF text layer?** It provides characters and positions without rasterization loss or OCR compute. I decide page by page so a digital cover cannot hide a scanned attachment.
2. **How do you prevent leakage?** Both versions of each document share an ID. Only the training split feeds optimization. Layouts 8 and 9 are reserved for the final test. The generator still shares names and vocabulary, a limitation.
3. **How do you detect a table?** I cluster tokens by vertical position, sort them left to right, find headers and parse a description followed by numeric columns. This works for aligned tables. Merged cells and wrapped descriptions need stronger structure detection.
4. **Why LangGraph?** It makes retry conditions and the termination path explicit. The graph ranks attempts by hard errors, missing rows, issue count and missing fields. A single pass would be simpler if retries did not help.
5. **Is the confidence score a probability?** No. It reflects matching source lines and validation warnings. A text-layer match scores 100 even when its semantic label could be wrong. I would calibrate with independently reviewed labels before allowing automatic decisions.
6. **How is row F1 computed?** Match the multiset of normalized descriptions, quantities, prices, amounts and tax rates. Count duplicates. Divide twice the matched count by predicted plus expected rows. Order is ignored.
7. **Why can a correct total still be unsafe?** The vendor, registration number or individual quantities could be wrong. The UI keeps source evidence available and validates line arithmetic and taxes on the server.
8. **What does LoRA change?** Low-rank matrices on query and value projections learn a small update while base weights stay frozen. My pilot used 16 training examples. That is enough to exercise the experiment, far too few to establish generalization.
9. **How do you handle outages?** Hybrid extraction falls back to rules. A missing embedding service leaves the keyword index usable. Without generation, search displays excerpts instead of a composed answer. Explicit LLM mode surfaces errors.
10. **What would deployment require?** Authentication, tenant isolation, encryption, retention controls, isolated parsing workers, larger Japanese evaluation sets and legal review of dependency licences. The local demo does not provide those production guarantees.
