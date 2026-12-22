# Make Fillable: accuracy on real forms

3.3.1 to 3.4.0 made form field detection fast. Until now nothing measured how
many fields it finds on real forms, so this work began with a score.

## How it was scored

Real fillable PDFs give the answer key: the fields their authors added.

- **Scans:** page pictures from CommonForms (Apache-2.0, on Hugging Face), no text layer.
- **Digital:** fillable PDFs from the `pixparse/pdfa-eng-wds` crawl with their fields removed.

A field counts as found at IoU 0.3 or more (for tick boxes also when each
centre is inside the other box). Rules were written against a development set.
A first held-out set showed two regressions (captions under ruled lines, drop
shadows); they were fixed, and the figures below come from a second held-out
set, afterwards. That set was scored once more after CI on Windows showed the
inside of a large letter taken for a field; the fix came from generated pages
in 40 fonts (787 such finds before it, 3 after, 2,910 in 3.4.0), not from the
set. The files are not in the repository.

## Result (527 unseen pages, 15,228 fields)

| | 3.4.0 | now |
|---|---|---|
| Digital: fields found | 75.2% | 82.2% |
| Digital: finds that are right | 78.9% | 82.2% |
| Digital: tick boxes found | 47.2% | 65.3% |
| Scan: fields found | 59.9% | 66.0% |
| Scan: finds that are right | 76.0% | 84.0% |
| Scan: tick boxes found | 44.8% | 54.5% |
| Scan: false tick boxes | 710 | 73 |

985 fields gained, 27 lost.

The key understates both versions. About 1 field in 7 on scans and 1 in 10 on
digital pages has nothing printed where it goes; of the rest, 75% (scan, was
68%) and 90% (digital, was 82%) are found. Many "wrong" finds are real blanks
("Signature: ____") that the author never made fillable.

## What changed

- `formmarks.py` (new): tick boxes and circles by shape, so symbol fonts,
  grey outlines and shadows work and letters (O, D, P) don't pass as boxes.
- Short blanks beside text (`__/__/____`), dotted rules on scans, long
  labelled lines on scans, boxes with digit marks, tinted boxes with a question.
- Tables: a label cell beside an empty one names it instead of becoming a
  field; centred figures are left alone; cells closed by a heading bar count.

## Cost

Button press: digital files 34 to 68 ms, scans 102 to 129 ms (development
set, 1 to 3 pages each). The quick look when a file opens is unchanged.

## Not done

- Blanks with nothing printed ("Name:        Phone:").
- One line with several captions under it is still one field.
- The Android app has its own detector, which this does not touch.
- A trained detector (FFDNet) was not used: its weights state no licence.
