# Fewer dead ends

*The last part of the plan in `2026-12-23-trustworthy-core-design.md`, asked for on 2026-12-24 together with "further
improvements overall" and a Mac build that follows the releases.*

## What stands in the way in 3.6.0

Measured on 174 real documents (PDF/A), 60 of them ordinary ones rather than forms (Make Fillable), and all tools on
those 60:

- **PDF/A-2 without Ghostscript works for 141 of 174 (81%).** Of the other 33, 20 have a font that isn't in the file and
  isn't installed here either, or only with other letter widths; 7 have CMYK in a place the conversion skips; 2 change
  how a page looks; 2 name a transfer function that changes nothing; 2 have a layer setting without a name.
- **Make Fillable finds "fields" in 32 of the 60 ordinary documents**, among them about 10 real forms: on charts and
  photos, on the dots of a table of contents, on dots that lead to a printed value, and in the space under text in the
  rows of a data table. In one real form it takes the free end of the label's row instead of the empty box under it.
- **Lines of justified text with very wide gaps are torn into words**, and their words end up in the wrong order in Word,
  HTML, Markdown and EPUB. Rare (3 of 174 documents), but the sentence is scrambled.
- **Tag and Redact** are the last tools over a minute for 1,000 pages.
- **The Mac download of 3.6.0 is missing** because GitHub had no free Mac three times, and nothing tries again.

## Goals

1. PDF/A-2 without Ghostscript for at least 97% of those documents, each with the same look as before.
2. Make Fillable: no fields on charts, photos, contents lists and filled-in tables, without finding fewer real fields
   (2 sets of labelled forms: 331 and 442 pages) than 3.6.0.
3. A line of justified text stays one line, however wide its gaps, and columns stay apart.
4. Tag clearly faster on long files, with the same result. Redact only where its result can't change.
5. A release gets its Mac file without anyone watching.

## Not goals

PDF/A-1 for files with transparency (the standard forbids it; ZPDF says to choose PDF/A-2). Fonts for Chinese, Japanese
or Korean when none is installed: ZPDF says which kind is needed. New tools.

## How

- **Fonts:** where no installed font has the original's widths, the nearest one is put in with each letter made as wide
  as the PDF says. That is what every reader shows for such a file anyway, now fixed in the file. The notes name the
  stand-in. A letter the stand-in lacks still stops the conversion.
- **Colour:** CMYK in transparency groups, colour tables of pictures and shadings is converted too.
- **Make Fillable** gets a look at what surrounds a blank: curves across a grid (a chart), a printed value at the end of
  the dots, a table that is already filled in. The page check of 3.4.3 stays as it is.
- **Mac:** a small scheduled job looks every few hours whether the newest release has its Mac files. If they're missing
  because no Mac was free, it starts that build again. If the build itself fails, it doesn't try again but fails, so
  GitHub sends a mail.

## Failure would be

A PDF/A file that looks different and says nothing; a real form with fewer fields than before; two columns read as one
line.
