# Week 4 RAG evaluation metrics

`evaluate_rag.py` compares each prediction with the corresponding case in
`data/evaluation/rag_gold.json`. Expected facts and sources are read only from
the gold set, not copied into predictions.

## Metrics

**Type accuracy:** for each case, 1 when the predicted `type` matches the
gold `type` (`answerable`, `unanswerable`, or `unauthorized`), otherwise 0.
Overall type accuracy is the number of cases with a matching type divided by
the total number of cases:

`Accuracy = correct type predictions / total cases`

**Source Recall@5:** for answerable cases, 1 when the expected source appears
among the first five citation document IDs, otherwise 0. Overall Recall@5 is
the mean across answerable cases. This measures coverage in the top five, not
the source's rank within that set:

`Recall@5 = answerable cases with expected source in top-five citations / total answerable cases`

**Answer precision, recall, and F1:** for answerable cases, the predicted
answer and expected fact are lowercased, punctuation is removed, and articles
`a`, `an`, and `the` are ignored. Token overlap preserves repeated tokens.
Let `TP` be the number of overlapping tokens, `FP` the number of predicted
tokens that do not overlap the expected fact, and `FN` the number of expected
tokens that were not predicted. Then:

- `Precision = TP / (TP + FP)`
- `Recall = TP / (TP + FN)`
- `F1 = 2 × Precision × Recall / (Precision + Recall)`

Token overlap preserves repeated tokens. Overall values are means over
answerable cases. A missing answer scores zero for all three.


**Example:** expected fact `Linh Nguyen owns documentation` has four tokens:
`Linh`, `Nguyen`, `owns`, and `documentation`. The prediction
`Linh Nguyen owns documentation across project teams` has seven tokens.
Matching the token counts gives `TP = 4` (the four shared tokens), `FP = 3`
(`across`, `project`, and `teams`, which are extra predicted tokens), and
`FN = 0` (no expected tokens are missing). Therefore:

- `Precision = 4 / (4 + 3) = 4 / 7 ≈ 0.57`
- `Recall = 4 / (4 + 0) = 1.00`
- `F1 = 2 × 0.57 × 1.00 / (0.57 + 1.00) ≈ 0.73`

## Passing rule

An answerable case passes when its predicted type is correct, its expected
source is in the top five citations, and answer F1 is at least **0.8**.
Unanswerable and unauthorized cases pass when their predicted type matches the
gold type. HTTP status, abstention details, and token/cost usage are not scored.
Answer and source metrics are blank for non-answerable cases.

The final `OVERALL` row in `results/evaluation_report.csv` reports aggregate
type accuracy, Recall@5, precision, recall, and F1. Answer metrics are means of
per-case scores, not pooled token counts.