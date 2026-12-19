# Engine Refresh & Optimization — Design

*2026-12-19 · approved in conversation*

## Intent
Optimize and improve ZPDF by moving its engines to the newest and best
available versions — but only where "newer" is measurably better (quality,
speed or memory) and stays offline-first and permissively licensed.

## Findings that shape it
- Python PDF libraries (pypdf, pikepdf, pypdfium2, Pillow, …) use minimum-only
  pins, so fresh installs already get the latest releases. No work there beyond
  optional floor bumps.
- OCR "best" quality already uses PP-OCRv6 medium; the per-script standard
  readers still use PP-OCRv5 mobile. rapidocr 3.10.1 ships PP-OCRv6 tiny/small/medium.
- No MADLAD successor from Google. Newer translation models often carry
  non-commercial/custom licences.
- Manga AI (bubble detector, Baberu OCR, LaMa-Manga) and Kokoro TTS are pinned
  2024–25 model files.
- Android: three open Dependabot PRs (#271 minor group, #272 AGP 8.7 → 9.5,
  #273 ML Kit Document Scanner 16.0.0-beta1 → 16.0.0).

## Goals
1. Current, stable Android dependencies.
2. Faster and/or more accurate standard OCR via PP-OCRv6, without regressions.
3. An evidence-based recommendation for translation, manga AI and TTS models.
4. Every swap measured before/after.

## Non-goals
- Rewriting engines or adding new engine families just because they are new.
- Raising Python version floors or dropping supported platforms.

## Anti-goals (failure even if it "works")
- A model that is slower or heavier without a clear quality win.
- Adopting anything not Apache/MIT/BSD-style (or equivalent permissive) licensed.
- Anything requiring network/cloud at use time, or a GPU.

## Approaches considered
- **A. One big "upgrade everything" change** — fast to describe, impossible to
  verify or roll back piecemeal. Rejected.
- **B. Phased, measured tracks (chosen)** — each track ships separately with
  its own gate. Picked because each engine has different risk and evidence.
- **C. Research only, no code** — safe but doesn't deliver the improvement asked for.

## Tracks (in order)
1. **Android dependencies.** Land the minor-group bumps and ML Kit Scanner
   16.0.0 stable together; then the AGP 9.x migration as its own change.
   Gate: Android JVM unit tests + release APK build in CI.
2. **OCR standard tier → PP-OCRv6.** Use PP-OCRv6 *small* for the standard
   tier where it covers the script; keep PP-OCRv5 per-script readers as
   fallback for scripts v6 does not cover. Gate: `tests/ocrscore.py`
   accuracy not lower, time not higher than v5 on the repo's OCR pages.
3. **Research pass: translation, manga AI, TTS.** For each, a short comparison
   doc (current vs best candidates: licence, size, CPU speed, sample quality).
   The owner picks before any swap; swaps then follow as their own changes.
4. **Optimization within each track**, measured with `packaging/benchmark.py`
   / the track's own benchmark.

## Left to the builder
Exact file edits, test additions, version-floor housekeeping, how comparisons
are scored, and CHANGELOG/version-bump wording per release convention.
