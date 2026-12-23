# Fast long files

*Part 3 of the plan approved on 2026-12-23 ("Fast long files. Each page read once, all cores used: 1,000 pages in
under a minute"); started on "Yes" to "start on the 1,000-page speed work next".*

## Where the time goes in 3.5.0

200 pages of 60 ordinary documents, 4 cores at 2.3 GHz, times five for 1,000 pages:

| Tool | 1,000 pages | Tool | 1,000 pages |
|---|---|---|---|
| EPUB | 350 s | Redact (as pictures) | 130 s |
| Markdown | 330 s | Comic archive | 115 s |
| Word, text that flows | 330 s | Redact | 105 s |
| Web page | 305 s | Redline | 100 s |
| Notes bundle | 295 s | Compare | 90 s |
| PowerPoint | 230 s | Excel | 90 s |
| Word | 215 s | Find bookmarks | 85 s |
| Compress | 180 s | Pictures of the pages | 80 s |
| Tag | 140 s | Find form fields | 50 s |

All others take less than 35 s. The slow ones use one core, and up to 5 MB of memory for each page, so a long file
can need several GB. Of a converter's time, 42% goes into reading every page a second time, with another program part
(pdfplumber), only to find tables; 25% into the first reading.

## Goals

- Every tool in the table: 1,000 ordinary pages in under a minute on a computer with 4 cores, faster with more.
- The same results as before. Where a table is found differently, it's looked at, and it's not worse.
- Memory that doesn't grow with the length: at most about 2 GB for 1,000 pages.
- The computer stays usable: the work runs at a lower priority. Cancelling works at once, and no process is left
  behind when the app ends, however it ends.
- Short files are not slower: starting workers takes about a second, so they start only when they save time.

## Approaches

| Way | For | Against |
|---|---|---|
| Threads | Simple | Python runs one at a time; pdfium allows only one |
| Processes that hand every page back read | Simple for the tools | Handing over millions of characters takes as long as reading them |
| **Processes that keep their pages until they're written** (chosen) | Little is handed over; memory stays low | The tools' work is split in two steps |
| Another PDF reader | Faster still | Everything built on the present one starts over |

## How it works

- **`workers.py`**: a small pool. Each worker is a program of its own, with one pipe to the app: it ends when the pipe
  closes. A run of pages is one job; answers come back in the order of the pages, with progress. When workers can't be
  started or one dies, the same work is done in the app itself.
- **Two steps for converters**: a worker reads its pages and answers with what only the whole document can decide
  (text sizes, lines that repeat at the top and bottom). The app puts that together and sends it back, and the workers
  write their pages. In between, the pages are kept packed.
- **Each page read once**: tables are found with the characters and lines that the page reading already has, instead
  of reading the page again.
- **Less asking per character**: what's the same for a piece of text (font, colour) is asked once.
- Tools that work on each page by itself (compare, redact, pictures, Compress) hand their pages out as they are.

## What would make it a failure

- A result that differs without a reason that can be named.
- An app that takes all memory on a small computer, or leaves processes running.

## Checked with

The outputs of 3.5.0 for the same files: the 60 documents, 174 forms, about 500 single pages with tables and charts,
the drawings, and two files of 1,000 pages.
