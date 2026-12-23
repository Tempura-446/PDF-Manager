# Trustworthy Compress and PDF to Word: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compress and its neighbours never save a damaged page unnoticed, and PDF to Word gives Word files that look like the PDF and can be edited.

**Architecture:** `looks.py` draws pages before and after a tool ran and names those that changed. `wordpage.py` turns a `layout.Page` plus what is drawn on it (`drawn.py`) and its grids (`grids.py`) into a tree of regions, paragraphs, tables and placed shapes; `docxwrite.py` writes that tree as WordprocessingML. `office.pdf_to_word` uses it as engine `"page"`; the present converter stays as `"basic"`.

**Tech Stack:** Python 3.10+, pypdfium2, Pillow, NumPy (all present); no new dependency.

**Spec:** docs/superpowers/specs/2026-12-23-trustworthy-core-design.md

## Global Constraints

- Same page count on at least 9 of 10 files of the 76-file set, drawn by LibreOffice (now 19 of 76).
- Words kept: no file below what `basic` keeps by more than 1 point.
- Text stays in the body as paragraphs and table cells; only turned text and text on pictures may be in shapes.
- PDF to HTML, Markdown, EPUB and PowerPoint give the same output as before.
- A tool's check adds at most about 15 ms a page.

## Review Focus

- A page wider than Word allows (22 in, 1584 pt), such as a drawing: the page is scaled to fit, not refused by Word.
- Two pages of different sizes or turned: each Word page has its own size.
- A page with thousands of drawn lines (a map, a drawing): one picture, not thousands of shapes; a file Word can open.
- Fonts not on the computer, and right-to-left or CJK text: the letters are all there, and lines keep their count.
- An encrypted, damaged or empty page: what `basic` does today, no crash; a check that can't draw a page says nothing.

---

### Task 1: Compress reads pictures with a colour table itself

**Files:** Modify `pdfmanager/imaging.py` (`_decode`); Test `tests/test_looks.py` (new)

**Interfaces:** Produces `_indexed(obj) -> Image | None`, used by `_decode` before pypdf's reader.

- [ ] Test `test_a_colour_table_with_a_byte_too_many_keeps_its_colours`: an 8-bit `/Indexed` picture (ICC or DeviceRGB base, 16 colours) whose table is 49 bytes; after `core.compress(level="high")` the page drawn differs from the original by < 8 grey levels on average. Same for a table given as a string, one byte short, base DeviceGray and DeviceCMYK, and 4-bit samples.
- [ ] See it fail (black), write `_indexed` (samples unpacked, table padded with zeros or cut, `numpy.take`), see it pass, commit.

### Task 2: The look is checked

**Files:** Create `pdfmanager/looks.py`; Modify `pdfmanager/imaging.py` (`downsample_images(..., keep=frozenset())`), `pdfmanager/core/security.py`, and where repair, sanitize, make-safe, tag, PDF/A and flatten write their result; Test `tests/test_looks.py`

**Interfaces:** Produces `looks.changed_pages(before, after, password=None, allow=0.0) -> list[int]` (0-based) and `looks.check(before, after, what, password=None)`, which raises `core.PdfManagerError` naming the pages and removes `after`.

- [ ] Tests: a page whose picture went black, whose text went missing, or which is blank is named; JPEG noise, a smaller picture and a slightly different font are not; a file that can't be drawn gives `[]`.
- [ ] Test: with `imaging._decode` made to return black for one picture, `compress` keeps that picture as it was, shrinks the others, and adds the note "1 page kept its original pictures".
- [ ] Test: a tool whose writer blanks a page raises, names page 2, and leaves no output file.
- [ ] Run all 76 files through the checked tools: no refusals that a look at the pages doesn't justify. Commit.

### Task 3: What is drawn on a page

**Files:** Create `pdfmanager/drawn.py`; Test `tests/test_drawn.py`

**Interfaces:** Produces `Stroke(x0, y0, x1, y1, width, color)` (upright or level), `Box(x0, y0, x1, y1, fill, stroke, width)`, `Art(box)` (anything else), `read(page, geometry) -> list` in drawing order; thin filled rectangles are strokes; what is clipped away, white on white or invisible is left out.

- [ ] Tests on a reportlab page: a line, a thin filled bar, an outlined and a filled box, a dashed line, a curve, a clipped-away line, on a page turned by 90. Implement, commit.

### Task 4: Grids

**Files:** Create `pdfmanager/grids.py`; Test `tests/test_grids.py`

**Interfaces:** Consumes Task 3. Produces `find(strokes, boxes, lines) -> (list[Grid], used)`; `Grid(xs, ys, cells)`, `Cell(row, col, rows, cols, fill, borders)` with `borders` = {"top"|"left"|"bottom"|"right": (width, color)}.

- [ ] Tests: 3 x 4 with empty cells; merged cells; a grid open at its sides (level lines only, two or more columns of text); two separate grids; a single box is no grid; a chart's bars and axis lines are no grid. Implement, commit.

### Task 5: Regions, paragraphs and tabs

**Files:** Create `pdfmanager/wordpage.py`; Test `tests/test_wordpage.py`

**Interfaces:** Produces `convert(path, output, password=None, pages=None) -> Path`; internally `read(doc, index) -> Sheet(width, height, body, placed)`, `body` a list of `Para | Table | Columns`.

- [ ] Tests (reading the .docx back with `zipfile`): page size and page count; a two-line paragraph is one `w:p`; label and value on a line are one `w:p` with a tab at the value's x (±1 pt); a line to write on is a tab with an underscore leader; two columns are two cells in reading order; an empty grid keeps all its cells, widths ±1 pt; font, size, colour, bold; headings, list items, links and footnote marks as `basic` has them.
- [ ] Implement with exact line heights and space above from the page's baselines, and `w:w`/`w:spacing` from the width the text had. Commit.

### Task 6: Placed things

**Files:** Modify `pdfmanager/wordpage.py`; Create `pdfmanager/docxwrite.py`; Test `tests/test_wordpage.py`

- [ ] Tests: a logo is an anchored picture at its place; a filled heading bar is a shape behind its text; turned text is in a turned shape; 5,000 lines are one picture; a page wider than 1584 pt is scaled. Implement, commit.

### Task 7: The converter people get

**Files:** Modify `pdfmanager/office.py`, `pdfmanager/cli/parser.py`, `pdfmanager/server/operations/catalog.py`, tests that name the built-in engine

**Interfaces:** `TO_WORD_ENGINES = ("auto", "word", "page", "basic", "layout")`; `auto` without Word is `"page"`; `"page"` falls back to `"basic"` with a note if a file defeats it.

- [ ] Tests: `auto` gives `"page"`; a failure inside `wordpage` gives `"basic"` and a note; the menu's choices. Implement, commit.

### Task 8: Measured, and the rough edges

- [ ] Score all 76 files; look at the 12 least alike; fix what is general, not what fits one file; again until the constraints hold.
- [ ] The five Review Focus inputs, a test each. The full test suite in parallel parts. CHANGELOG. Commit.
