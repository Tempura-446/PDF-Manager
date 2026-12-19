# OCR speed: 10x faster scans (design)

Date: 2026-12-19. Status: approved approach ("go ahead with both steps").

## Intent

OCR feels slow on everyday scans (letters, invoices, forms). Make it at
least 10x faster where that costs no accuracy, and offer a Fast setting
for plain pages that trades a little accuracy for speed, kept only if the
OCR score set shows the loss is small.

## What the measurements showed (10-page scan, 4 cores)

- 73 s serial / 62 s with the worker pool. 53 s of it is table-cell
  re-reads: up to 48 per ruled-table page, each running the full text
  detector on a thin crop that the detector upscales to page size
  (~0.8 s per cell). Recognition alone on a one-line cell: 0.07 s.
- A plain page: ~1.1 s model (detector at 2000 px), ~0.8 s rendering and
  clean-up. Detector-only downscale (recognition still on the full
  image): 1440 px 0.7 s, 1024 px 0.43 s, no accuracy change on letter,
  two-column and small-print pages.
- The pool runs 2 workers x 2 threads on 4 cores; one slow table page
  per worker kept it from helping.

## Goals

1. Step 1, no accuracy cost: table-heavy documents ~10x faster.
2. Step 2: a "Fast" OCR quality: plain pages >= 2x faster again, with
   CER on the OCR score set within +0.5 percentage points of Standard.

Non-goals: new models, GPU work, changing Best quality.
Anti-goals: any measurable accuracy loss in Standard; a Fast mode that
mangles small print or tables.

## Approaches considered

- A. Make cell re-reads cheap (recognition-only for one-line cells,
  skip re-reads of empty/rule-remnant slivers), keep Standard models.
  Chosen for step 1: removes the 53 s with no change to what is read.
- B. Lower the detector resolution for everyone. Rejected for Standard:
  the score set has to prove it, so it goes into Fast first.
- C. Switch Standard to the Tiny model. Rejected: much worse on CJK.

## Design

Step 1 (Standard and Best):
- `ocrtables.refine_tables`: a cell whose crop is one text line tall
  (height <= ~2x the page's median line height, or no lines yet and
  height under that) is re-read with recognition only (new
  `read_line_fn`, engine called with `use_det=False`); taller cells keep
  the full read. Thin slivers whose only "ink" is a ruling line remnant
  (ink check after trimming a few px off each edge) are not re-read.
- Worker pool: size it to measured best throughput on the machine's
  cores (benchmark 2x2 vs 4x1) and order tasks so slow pages go first.

Step 2 (new quality "fast"):
- `_engine(quality="fast")`: Standard models with
  `Det.limit_type=max`, `Det.limit_side_len=1024`.
- Fast skips the extra passes that each re-run the detector: phone-photo
  straightening re-read, small-print 2x/450 dpi re-reads; low-confidence
  and table-cell retries stay but use recognition-only crops, capped
  lower.
- Exposed wherever quality is chosen (CLI `--quality fast`, Settings
  OCR accuracy, API), default stays Standard. ocrscore gets `fast`.

## Verification

`tests/ocrscore.py` Standard numbers unchanged after step 1; Fast within
the CER budget; the 10-page timing script before/after; full test suite.
