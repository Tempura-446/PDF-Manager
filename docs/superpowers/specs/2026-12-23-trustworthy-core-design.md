# Making the main tools trustworthy: Compress and PDF to Word first

*Approved in conversation on 2026-12-23: "go ahead with the plan, start with Compress and PDF to Word".*

## Why

ZPDF has 80 tools. Run on 40 to 76 real documents, they don't crash and are quick, but some results can't be
trusted: Compress turned a logo into a black box and said nothing, and PDF to Word kept the words but lost the
page (8 of 32 files kept their page count). More tools would not help; the main ones being right would.

## Goals, in order (a release each)

1. **Nothing gets damaged.** Fix the Compress bug. Tools that shouldn't change how a page looks compare their
   result with the original, and say so instead of saving a damaged file.
2. **Word files that look like the PDF.** Lines, boxes, tables, columns and page breaks are kept, with text that
   can still be edited. Same page count on at least 9 of 10 files of the test set.
3. **Fast long files.** Each page read once, all cores used: 1,000 pages in under a minute.
4. **Fewer dead ends.** PDF/A without Ghostscript; no form fields on charts.

This document covers 1 and 2. 3 and 4 get their own.

## Not goals

New tools. Changing PDF to HTML, Markdown, EPUB or PowerPoint. Replacing Microsoft Word where it's installed.

## What would make it a failure

- A Word file that looks right but can't be edited (every line a box of its own, as LibreOffice's "Exact layout").
- A check that cries wolf: a tool refusing good files, or taking much longer than now.
- Losing words that are kept today.

## Approaches to PDF to Word

| Way | For | Against |
|---|---|---|
| Text boxes at fixed places | Looks exactly right | Can't be edited as a document |
| The present flowing text, with more kept | Easy to edit | Positions are lost before the writer sees them: never the same pages |
| **Real paragraphs and tables, set where the page has them** (chosen) | Looks right and stays a document | The most work |

Chosen as part of the approved plan ("keep lines, boxes, tables, columns and page breaks, with text you can still
edit").

## How it works

- Every PDF page is a Word page of the same size. Text is in paragraphs of the page's own font, size and colour, with
  exact line heights and the space above them that the page has; pieces side by side on a line are set with tab
  stops, and lines to write on are tab leaders, so they move with their text.
- Grids are Word tables with the page's column widths, row heights, borders and shading, empty cells too.
- Regions side by side (columns, panels) are cells of a table without borders.
- Pictures, boxes and other drawn lines stay at their place on the page, behind the text.
- Headings, list items and links are what they are today.
- Letters are narrowed or widened a little when the font at hand has other widths, so that lines end where they did.
- A scanned page with a text layer is converted as today (its text flows).
- The present converter stays available as "Text that flows".

## How the look is checked (Compress and others)

The first page drawn small, before and after, says little about a 1,000-page file, so every page is compared, at a
low resolution, in the tool's own time budget. Compress first puts the original pictures of a changed page back;
only if that doesn't help does it refuse. The other tools refuse, naming the pages.

## Measured on

The 76 real digital documents used for Make Fillable (`dg/dev`, `dg/h2`), before and after: page count, likeness of
the pages drawn by LibreOffice, words kept, time. LibreOffice stands in for Word, which isn't available here.
