# Engine Refresh — Tracks 1 & 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring the Android app's dependencies and build tools to current stable releases, and make Standard-quality OCR use PP-OCRv6 Small by default when it measures at least as good as today's PP-OCRv5.

**Architecture:** Track 1 edits only the Gradle build files and the two CI workflows that build Android; there is no Android SDK in the dev container, so CI (dispatched on this branch) is the build/test gate. Track 2 changes the Standard path in `pdfmanager/ocr/models.py::_engine` to fetch PP-OCRv6 Small once on first use and fall back silently to rapidocr's bundled PP-OCRv5 when offline, blocked by policy, or the download fails — gated on an `ocrscore.py` comparison first.

**Tech Stack:** Gradle Kotlin DSL, Android Gradle Plugin, Kotlin, GitHub Actions; Python 3.10+, rapidocr 3.10.x, onnxruntime, pytest.

**Spec:** `docs/superpowers/specs/2026-12-19-engine-refresh-design.md`

## Global Constraints

- Offline-first: nothing may require network at use time; a failed/blocked download must degrade to the current behaviour, never an error.
- Permissive licences only (Apache/MIT/BSD-style). PP-OCRv6 is Apache-2.0.
- No GPU requirement; CPU path must not get slower.
- Python floor stays `>=3.10`; Android `minSdk` stays `26`.
- Release convention: version bumps touch `pdfmanager/__init__.py`, `mobile/android/app/build.gradle.kts` (`versionCode`/`versionName`), `packaging/winget/Tempura446.ZPDF.yaml`, `packaging/homebrew/zpdf.rb`, and a new top `CHANGELOG.md` section. Next version: **3.2.0** (Task 6 only).
- Commits end with the session's Co-Authored-By / Claude-Session trailer lines. Push only to `claude/trusting-darwin-1sl0s7`. No PR unless the owner asks.

## Review Focus

1. **Offline user on Standard OCR** — no internet / `disable_network` policy: OCR must still work on bundled v5 with no error and no repeated multi-second download attempts per page. → Task 4 `test_standard_ocr_falls_back_to_bundled_when_offline` + `test_failed_v6_fetch_is_not_retried_every_engine_build`.
2. **Non-Latin script OCR (Russian, Arabic, Korean, …)** — must keep using its PP-OCRv5 per-script reader; v6 must not hijack it. → Task 4 `test_script_ocr_keeps_v5_per_script_reader`.
3. **Language-pack OCR model installed** (`rec_model_path`) — must keep using the pack's model. → Task 4 `test_language_pack_rec_model_is_not_replaced_by_v6`.
4. **Corrupted v6 download** (SHA mismatch) — fall back to bundled v5, not crash. Covered by the same fallback path as (1); asserted in `test_standard_ocr_falls_back_to_bundled_when_offline` via a fetch that writes wrong bytes.
5. **Android release build with R8** — new library versions can break minified release builds even when debug unit tests pass. → Tasks 1–2 gate on `assembleRelease` in `build-app.yml`, not just unit tests.

---

## Track 1 — Android dependencies

### Task 1: Minor library bumps, ML Kit Scanner stable, Kotlin 2.5

Supersedes Dependabot PRs #271 and #273 (close them only if the owner asks).

**Files:**
- Modify: `mobile/android/build.gradle.kts`
- Modify: `mobile/android/app/build.gradle.kts`

**Interfaces:**
- Produces: a build on AGP 8.7.2 + Kotlin 2.5.0 that Task 2 upgrades.

- [ ] **Step 1: Apply the version bumps** exactly as Dependabot proposed:
  `appcompat 1.8.0`, `material 1.14.0`, `recyclerview 1.4.0`, `cameraXVersion = "1.7.0"`, `robolectric 4.18.1`, `play-services-mlkit-document-scanner 16.0.0`, Kotlin plugin `2.5.0`.
- [ ] **Step 2: Migrate `kotlinOptions { jvmTarget = "17" }`** (an error since Kotlin 2.2) to a top-level
  `kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }` block in `app/build.gradle.kts`.
- [ ] **Step 3: Raise `compileSdk` to 36** only if Step 5 fails with an AAR-metadata "requires compileSdk 36" error (the new androidx/material/CameraX releases may require it). Leave `targetSdk = 35` (raising target changes runtime behaviour; out of scope).
- [ ] **Step 4: Commit and push** the branch.
- [ ] **Step 5: Dispatch CI on the branch and wait for it:**
  ```bash
  gh api -X POST repos/tempura-446/pdf-manager/actions/workflows/build-app.yml/dispatches -f ref=claude/trusting-darwin-1sl0s7
  ```
  Expected: job `android-apk` green — `testDebugUnitTest` passes and `assembleRelease` produces `app-release.apk`, and `verify_app_build.py android` passes. On failure, read the job log (`gh api repos/tempura-446/pdf-manager/actions/runs/<id>/jobs`), fix, push, re-dispatch. Desktop jobs in the same run are informational for this task.

### Task 2: Android Gradle Plugin 9.5.3 + Gradle 9

Supersedes Dependabot PR #272.

**Files:**
- Modify: `mobile/android/build.gradle.kts`, `mobile/android/app/build.gradle.kts`
- Modify: `.github/workflows/tests.yml` (job `android-unit-tests`), `.github/workflows/build-app.yml` (job `android`): `gradle-version`
- Possibly modify: `mobile/android/gradle.properties`, `mobile/android/app/proguard-rules.pro`

- [ ] **Step 1:** Set `com.android.application` to `9.5.3`.
- [ ] **Step 2:** Set `gradle-version` in both workflows to the minimum Gradle that AGP 9.5 requires (from the AGP 9.5 release notes' compatibility table; confirm the version exists at `https://services.gradle.org/versions/all`).
- [ ] **Step 3: Adopt AGP 9's built-in Kotlin:** remove `id("org.jetbrains.kotlin.android")` from both build files (AGP 9 rejects it unless `android.builtInKotlin=false`). Keep the `kotlin { compilerOptions { … } }` block from Task 1 if AGP's built-in Kotlin accepts it; otherwise move `jvmTarget` to what the AGP 9 migration guide prescribes.
- [ ] **Step 4:** Fix any other AGP 9 removals the build reports (e.g. deprecated DSL in `packaging {}` / `testOptions {}`), changing only what the error names.
- [ ] **Step 5: Commit, push, dispatch** `build-app.yml` as in Task 1 Step 5, **and** `tests.yml` (`…/workflows/tests.yml/dispatches`). Expected: `android-apk` and `Android Unit Tests (JVM)` both green.

## Track 2 — Standard OCR → PP-OCRv6 Small

### Task 3: Benchmark gate (PP-OCRv5 bundled vs PP-OCRv6 Small/Tiny)

**Files:**
- Create: `docs/superpowers/reports/2026-12-19-ocr-v6-standard-benchmark.md`

- [ ] **Step 1:** `pip install -e ".[ocr]"`. PP-OCRv6 weights come from `www.modelscope.cn`; if the sandbox proxy refuses it, request that host for this environment (update_environment) before continuing.
- [ ] **Step 2:** Run `python tests/ocrscore.py --engine builtin --out <scratch>/v5.md` with no v6 weights in `models_dir()` (set `XDG_DATA_HOME` to an empty temp folder so `appdata.data_dir()` starts clean).
- [ ] **Step 3:** Install v6 Small into that data dir (`python -c "from pdfmanager import models_manager; models_manager.download_model('ppocr_v6_small')"`), re-run → `v6small.md`; repeat with only Tiny installed → `v6tiny.md`.
- [ ] **Step 4:** Write the report: a table per page type of CER, WER, numbers-exact, seconds for v5 / v6 Small / v6 Tiny, plus totals, machine, and versions.
- [ ] **Step 5: Decide.** Proceed to Task 4 with **Small** only if total CER and WER are ≤ v5 and total seconds ≤ 1.10 × v5. If Small fails but Tiny passes, use Tiny in Task 4 (replace "small" with "tiny" there). If neither passes: commit the report, stop Track 2, and report to the owner.
- [ ] **Step 6:** Commit the report.

### Task 4: Standard tier fetches PP-OCRv6 on first use, falls back to bundled v5

**Files:**
- Modify: `pdfmanager/ocr/models.py` (`_engine` standard branch; new helper)
- Modify: `pdfmanager/ocr/__init__.py` (re-export the new helper and flag, like the existing `_installed_standard_v6`)
- Modify: `tests/test_latest_modules_v87.py::test_standard_ocr_auto_activates_installed_pp_ocrv6_small` (its "before download: zero-download default" assertion no longer holds)
- Test: `tests/test_ocr_standard_v6_default.py` (new)

**Interfaces:**
- Consumes: `_v6_tier_model(kind, tier)` and `_installed_standard_v6()` (existing, `pdfmanager/ocr/models.py`).
- Produces: `_standard_v6_models() -> tuple[str, Path, Path] | None` in `pdfmanager/ocr/models.py` — returns `(tier, det_path, rec_path)`: installed weights if present, else fetches the Task 3 tier once; returns `None` on any `core.PdfManagerError` (offline, policy, SHA mismatch) and sets module flag `_standard_v6_failed = True` so later engine builds in the process skip the fetch. `reset()` clears the flag.

- [ ] **Step 1: Write the failing tests** in `tests/test_ocr_standard_v6_default.py`, reusing the fake-`rapidocr` module, `models_dir` monkeypatch and fake `_fetch` pattern from `test_standard_ocr_auto_activates_installed_pp_ocrv6_small`:
  - `test_standard_ocr_fetches_v6_small_on_first_use`: empty models dir; `ocr.recognise(blank, quality="standard")` → captured params have `Det.ocr_version == PPOCRV6`, `Det.model_type == SMALL`, `Rec.model_type == SMALL`; both `v6_small_{det,rec}.onnx` exist.
  - `test_standard_ocr_falls_back_to_bundled_when_offline`: `_fetch` raises `OSError` → no exception; `"Det.ocr_version" not in params`. Second variant: `_fetch` writes wrong bytes (SHA mismatch) → same outcome, no `.onnx`/`.part` left behind.
  - `test_failed_v6_fetch_is_not_retried_every_engine_build`: `_fetch` raises `OSError` and counts calls; recognise once, then `ocr._engines.clear()` (drops cached engines but keeps the failure flag), recognise again → `calls == 1`.
  - `test_script_ocr_keeps_v5_per_script_reader`: `quality="standard"` with `languages="rus"` → params `Rec.ocr_version == PPOCRV5`, `Rec.lang_type == "eslav"`; `_fetch` never called for v6.
  - `test_language_pack_rec_model_is_not_replaced_by_v6`: `_engine(quality="standard", rec_model_path=<tmp>/rec.onnx)` → `Rec.model_path` is that path, no v6 fetch.
- [ ] **Step 2:** Run `pytest tests/test_ocr_standard_v6_default.py -v` → first and third tests FAIL (no fetch happens today); the others may already pass.
- [ ] **Step 3: Implement `_standard_v6_models()`** and call it from the `quality == "standard" and script is None and not rec_key` branch of `_engine` in place of `_installed_standard_v6()`. Respect `_ocr_attr` late binding (`_ocr_attr("_v6_tier_model", _v6_tier_model)`) so tests can patch. Clear `_standard_v6_failed` in `reset()`.
- [ ] **Step 4:** Update the old test's "before download" block: with a failing `_fetch` it stays on the default; after `download_model("ppocr_v6_small")` it switches — keep its existing post-download assertions.
- [ ] **Step 5:** Run `pytest tests/test_ocr_standard_v6_default.py tests/test_latest_modules_v87.py tests/test_ocr.py tests/test_ocr_best_accuracy_stall.py tests/test_privacy.py -q` → all pass. (`test_privacy.py` inventories network calls; if it flags the new first-use fetch, add it to the inventory the same way the existing OCR model fetch is listed.)
- [ ] **Step 6:** Commit.

### Task 5: Wording — Settings/doctor/README say what Standard now uses

**Files:**
- Modify: `pdfmanager/ocr/engines.py` (comment on `SCRIPT_LANGUAGES`: v5 remains for per-script readers)
- Modify: `README.md` § "Offline OCR…": "PP-OCRv6 (Standard: Small, downloaded once ~8 MB; Best: Medium) with PP-OCRv5 per-script readers"
- Modify: `pdfmanager/models_manager.py` / `pdfmanager/static/settings.js` only if their PP-OCRv6 Small description says it must be installed manually — change to "used automatically by Standard; download now to use offline".

- [ ] **Step 1:** `grep -rn -i "ppocr_v6_small\|PP-OCRv6 Small\|zero-download" pdfmanager README.md` and update only text that is now false.
- [ ] **Step 2:** Run `pytest tests/test_latest_modules_v87.py tests/test_i18n.py -q` and `node --check pdfmanager/static/settings.js` → pass.
- [ ] **Step 3:** Commit.

### Task 6: Release notes and version 3.2.0

- [ ] **Step 1:** Bump to `3.2.0` / `versionCode = 3200` in all files listed in Global Constraints; add `## 3.2.0` to `CHANGELOG.md` summarising Tracks 1–2 with the Task 3 benchmark numbers.
- [ ] **Step 2:** `pytest tests/test_release.py tests/test_cross_platform_build_integration.py -q` → pass.
- [ ] **Step 3:** Commit and push.

## Final verification

- [ ] Full `python -m pytest -q` — no new failures beyond the 9 baseline browser/mypy failures recorded on 2026-12-19.
- [ ] `ruff check pdfmanager tests packaging` clean.
- [ ] Last `build-app.yml` dispatch: `android-apk` green on the final commit.
