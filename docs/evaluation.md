# Offline evaluation

The frozen [manifest](../data/manifest.json) assigns IDs 0–89 to development and 90–119 to two held-out column arrangements. Each ID has one rendered variant. Seed 42, Windows, Python 3.12.16, Tesseract 5.5.4, demo-v1 and commit b446406. See the [development](development.json) and [holdout](holdout.json) aggregates for exact dataset and policy digests, timestamps and input variants.

```sh
uv run python -m invoice_engine evaluate --split dev --mode offline --out work/dev.json
uv run python -m invoice_engine evaluate --split holdout --mode offline --out work/holdout.json
```

Use the setup in the README first. The cold parser runs per invoice in a new process with a single warm sequential worker. Timings include local submission and result reload and exclude generator time. Nearest-rank percentiles are machine-dependent. No model, prompt, external OCR, provider calls, tokens, retries or provider spend occurred. The real model comparison is pending authorization. Results measure synthetic inputs only.

| Measure | Development | Held out |
|---|---:|---:|
| Invoices | 90 | 30 |
| Recovered lines | 419/419 | 136/136 |
| Known categories correct | 413/413 | 134/134 |
| Exact subtotal, tax and gross | 84/90 (93.3%) | 27/30 (90%) |
| Correct automatic completions | 65/90 (72.2%) | 21/30 (70%) |
| Incorrect automatic completions | 0 | 0 |
| Sent for review | 25/90 (27.8%) | 9/30 (30%) |
| Expected holds detected | 18/18 | 6/6 |
| Unnecessary review | 7/72 (9.7%) | 3/24 (12.5%) |
| Technical failures | 0 | 0 |
| p50 / p95 | 1,382 / 2,254 ms | 1,339 / 2,115 ms |

Vendor, reference, currency and date each matched on 30 of 30 holdout documents. Of 32 pages, 20 were native and 12 used OCR. The 18 native-only invoices produced 77 matching rows. The 12 invoices containing at least one raster page produced 59. Classification used five supported classes. Precision and recall for descriptions, accuracy on matched known lines, end-to-end known accuracy and macro F1 were all 1.00. The product list deliberately overlaps the example catalog. This makes the classification exercise unusually easy. It does not establish general model accuracy.

The scorer case-folds and strips non-word characters, then pairs each expected description to the first unmatched identical prediction in document order. It never uses the predicted category to choose a match. Wrapped text joins first. Unmatched rows reduce precision or recall and known abstentions count as misses. The two held-out Bundle X lines were deliberately unclassifiable. Their withheld tax values reduce exact financial matches. Automatic correctness also requires matching quantities, prices, headers and totals with no expected hold. This does not measure every optional field or bounding-box quality.

## What went wrong

- Holdout 96, JPEG. A printed column and a quantity or unit price could not be read reliably. Expected gross 1465.70 became null and went to review. A matching description is insufficient evidence of numeric accuracy.
- Holdouts 100 and 115, skew. Both had all three amounts correct, including gross 1537.01 and 448.28. Residual text triggered an incomplete-row hold. Six development cases showed the same issue.
- Holdout 102. A printed amount one cent below computed gross 1648.75 was held as intended. Instruction-like notes were also held.

The original holdout is now observed. Create new template families for future tuning or a fresh blind test. No customer savings, reliability guarantee or jurisdictional claim follows from these figures.
