# Standard OCR: PP-OCRv6 benchmark (Track 2, Task 3)

*2026-12-19 · `python tests/ocrscore.py --engine builtin` · Linux x86_64, 4 vCPU, Python 3.13, rapidocr 3.10.1, onnxruntime 1.29.0*

## Finding

The "PP-OCRv5" baseline the plan assumed does not exist. **rapidocr >= 3.9.0
bundles PP-OCRv6 Small (`PP-OCRv6_det_small.onnx`, `PP-OCRv6_rec_small.onnx`)
inside its wheel as its default Standard model** (3.8.x bundled PP-OCRv4).
ZPDF requires `rapidocr>=3.10`, so Standard OCR already runs PP-OCRv6 Small.
The downloadable "PP-OCRv6 Small" pack fetched byte-identical copies (same
SHA-256) of the bundled files, which is why its column matches the default
exactly. Per-script readers (Russian, Arabic, Korean, Thai, Greek, Hindi, …)
remain PP-OCRv5: PP-OCRv6 ships only a multilingual model.

## Results

| Page | Bundled default CER / WER / s | Downloaded v6 Small CER / WER / s | v6 Tiny CER / WER / s |
|---|---|---|---|
| Clean, 300 dpi | 0.0% / 0.0% / 1.7 | 0.0% / 0.0% / 1.6 | 0.0% / 0.0% / 0.7 |
| 150 dpi | 0.0% / 0.0% / 1.4 | 0.0% / 0.0% / 1.3 | 0.0% / 0.0% / 0.5 |
| Faint print | 0.0% / 0.0% / 1.6 | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 0.6 |
| Skewed 3 degrees | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 0.7 |
| Noisy photocopy | 0.0% / 0.0% / 1.8 | 0.0% / 0.0% / 1.7 | 0.0% / 0.0% / 0.9 |
| Phone photo | 5.1% / 17.9% / 12.3 | 5.1% / 17.9% / 11.6 | 5.1% / 17.9% / 4.3 |
| Very faint, speckled | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 1.6 | 0.0% / 0.0% / 0.7 |
| Fax (100 dpi, black and white) | 0.2% / 1.2% / 0.8 | 0.2% / 1.2% / 0.8 | 0.0% / 0.0% / 0.3 |
| Blurred phone photo | 0.6% / 2.4% / 2.9 | 0.6% / 2.4% / 3.0 | 0.6% / 2.4% / 1.7 |
| Grey paper with a stamp across | 1.7% / 1.2% / 1.6 | 1.7% / 1.2% / 1.6 | 1.7% / 1.2% / 0.7 |
| Small print (7 pt) | 0.0% / 0.0% / 1.9 | 0.0% / 0.0% / 2.1 | 0.0% / 0.0% / 0.7 |
| Small print at 150 dpi | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 1.6 | 0.0% / 0.0% / 0.5 |
| Two columns | 0.2% / 2.2% / 1.4 | 0.2% / 2.2% / 1.6 | 0.0% / 0.0% / 0.6 |
| Three columns | 0.0% / 0.0% / 1.7 | 0.0% / 0.0% / 1.9 | 0.0% / 0.0% / 0.7 |
| Table of numbers | 0.0% / 0.0% / 1.4 | 0.0% / 0.0% / 1.5 | 0.0% / 0.0% / 0.6 |
| Form | 0.0% / 0.0% / 1.2 | 0.0% / 0.0% / 1.4 | 0.0% / 0.0% / 0.5 |
| Chinese | 1.6% / 20.0% / 1.2 | 1.6% / 20.0% / 1.3 | 7.8% / 80.0% / 0.6 |
| **Total seconds** | 37.4 | 37.6 | 15.3 |

CER = characters wrong, WER = words wrong. Numbers-exact was 100% everywhere
except v6 Tiny on Chinese (0%).

## Decision

- Gate (Small: CER/WER <= baseline, time <= 1.10x) passes trivially: Small *is* the baseline.
- Plan Task 4 (fetch v6 Small on first use) is dropped: it would download
  31 MB that is already installed. Instead the Small pack is reported as built
  in (never downloaded or removable).
- v6 Tiny is ~2.4x faster with equal accuracy on Latin-script pages but much
  worse on Chinese (80% WER vs 20%). It stays opt-in; its description now says so.
