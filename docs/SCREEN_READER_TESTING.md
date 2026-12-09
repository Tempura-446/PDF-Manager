# Screen Reader & Frontend Accessibility Verification Guide

ZPDF enforces accessibility both through automated Chromium Accessibility Tree (`AXTree`) verification in CI and manual assistive-technology testing prior to releases.

---

## 1. Automated CI Accessibility & Screen Reader Verification

- **CDP Accessibility Tree Suite (`tests/test_screen_reader_a11y.py`)**: Runs live against a real local ZPDF server in headless Chromium using Playwright's Chrome DevTools Protocol (`Accessibility.getFullAXTree`). Verifies:
  1. Required page landmarks (`navigation`, `main`) and `#skip-link` ("Skip to main content") activation via `Tab` + `Enter`.
  2. Accessible names (`name.strip() != ""`) on every visible interactive control (`button`, `a[href]`, `input`, `select`, `textarea`, `[role="button"]`, `[role="tab"]`, `[role="combobox"]`) so screen readers never announce "button" or "edit text" unlabeled.
  3. Live-region announcements (`role="alert"` on `#error`, `aria-live="polite"` on `#result`, `role="status"` on `#summary-live` / `#carried`) updated and reflected in the AXTree.
  4. Settings modal `role="dialog"`, `role="tablist"`, `role="tab"` (`aria-selected` updates and panel switching), and `Escape` dismissal restoring focus cleanly.
  5. Command palette `role="combobox"` (`aria-expanded`, `aria-controls="palette-list"`) and `role="listbox"` semantics.
- **Computed Contrast, Focus Ring & Layout Checks (`tests/test_a11y_fixes.py` + `tests/a11yfix.js`)**: Verifies 3:1 input border contrast in light & dark themes, solid 2px `:focus-visible` outlines, 24px minimum target sizes, required error banners, and non-obscured focus beneath sticky bars.

Run locally:

```bash
python3 -m pytest -v tests/test_screen_reader_a11y.py tests/test_a11y_fixes.py tests/test_accessibility.py
```

---

## 2. Manual Real Screen Reader Release Checklist

Perform this walkthrough on a built desktop/browser window before tagging major/minor releases.

### A. Windows — NVDA + Edge / WebView2
1. Launch NVDA (`Ctrl+Alt+N`) and open ZPDF.
2. Press `Tab` once from document start: confirm NVDA speaks *"Skip to main content, link"*, press `Enter`, and confirm focus moves into `<main>`.
3. Navigate landmarks (`D` key in NVDA browse mode): confirm *"Sections, navigation"* and main workspace landmarks are distinct and reachable.
4. Select a tool (e.g., **Rotate**) in the tool rail, upload or open a PDF, leave required input invalid or trigger an invalid password: confirm `role="alert"` (`#error`) interrupts cleanly with plain-language guidance rather than internal stack text.
5. Open **Settings** (`Alt`/`Tab` or button): confirm *"Settings, dialog"* announcement, move through **General / Language / Automation / Privacy / About** tabs via arrow/Tab keys (confirming *"selected, tab N of 5"*), and press `Escape` to confirm dialog closes cleanly.
6. Press `Ctrl+K` (Command palette): confirm combobox + expanded listbox semantics and press `Escape` to exit.
7. Open a PDF in **Reader**: test `Page` field, `Zoom` selector, search (`Ctrl+F` / find results list), and verify each search match row announces *"Open page N of \<file\>, button"*.

### B. macOS — VoiceOver (`Cmd+F5`) + WKWebView / Safari
1. Enable VoiceOver (`Cmd+F5`) and open ZPDF.
2. Open the Web Rotor (`VO+U`): inspect **Landmarks**, **Form Controls**, and **Headings** menus; verify every visible control has a clear human-readable label and no duplicate unlabeled entries.
3. Traverse tool options (`VO+Right/Left`) and confirm live status announcements when running a tool or closing a recent-file row (*"Removed ..., Undo"* toast action).

### C. Linux — Orca + AT-SPI2 + Chromium / QtWebEngine
1. Enable Orca (`Super+Alt+S`) and confirm `aria-live="polite"` / `role="status"` updates speak cleanly on file selection, job progress (`role="progressbar"`), and completion card.
2. Verify focus stays visible (`2px solid` ring) throughout keyboard-only `Tab`/`Shift+Tab` traversal with zero focus traps outside open modal dialogs.
