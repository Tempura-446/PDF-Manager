# The right point: implementation plan

**Goal:** a measuring click lands on the exact point meant, or the app says how far off it may be.
**Spec:** `docs/superpowers/specs/2026-12-23-measuring-right-point-design.md`
**Architecture:** `static/linework.js` (new) turns pdf.js's operator list into the visible lines, with the circle
or curve each belongs to. `static/snap.js` indexes them and ranks the points near a click, saying which rivals
there are. `static/measuring.js` shows that and keeps it with the measurement; `static/measure.js` rounds.
**Tests:** node modules run from pytest, as `tests/test_measure_vector_polish.py` does; one browser test.

## Global constraints

- No new dependency. Plain ES modules. `snap.js` keeps exporting what others import from it.
- New files carry the copyright line and are listed in `packaging/launcher.py`.

## Review focus

- A clip shape with thousands of edges over a dense sheet: reading must not freeze.
- A layer switched off that holds the cover over a line: the line must count again.
- A measurement saved by 3.5.0 (no accuracy kept): shows as before, no "±".
- Dragging, nudging, undo and deleting points: "±" follows its point or goes.
- Black-background drawings: white lines count.

## Tasks

- [ ] **1. Lines that show** (`linework.js`, `tests/test_linework.py`). `segmentsFromOperatorList(opList, OPS)`:
  clips (box and any shape, even-odd too), form and group frames, masks, see-through and white-on-blank left
  out, covers. Bits per line: 1/2 no end here, 4/8 cut here.
- [ ] **2. Circles and curves** (same files). `circles` [{cx, cy, r, full, err}], `shapeOf[i]`; fitted runs of
  curves or short lines; ovals' centres; `step`, the file's own grid.
- [ ] **3. Ranking, exact points, rivals** (`snap.js`, `tests/test_snap_points.py`). `candidates()` by distance
  plus a handicap per kind; points put on the true curve; `doubt(cands, index, slack)` -> { n, gap }.
- [ ] **4. Rounding** (`measure.js`, `tests/test_measure_rounding.py`). `formatInches(..., { round, ratio })`,
  areas alike, `formatOff(points, scale, ...)`.
- [ ] **5. In the reader** (`measuring.js`, `annotate.css` or the reader's CSS, `tests/test_right_point_ui.py`):
  hint, magnifier, "±", Check, the file's steps, the rounding choice; quantities show "±".
- [ ] **6. Prove it**: known drawing at four zooms, turned and cropped pages; unseen points on the 23 real
  drawings; reading time; the full test suite; changelog and help text.
