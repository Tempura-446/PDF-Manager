# Measuring, step 1: the right point

Approved 2026-12-23 ("go ahead with the plan, start with the right point"), as step 1 of four:
the right point, the right scale, true curves (DXF, arc lengths), scans.

## Why

Measuring should be "laser accurate". The arithmetic already is. What goes wrong is the point: with a
whole A1 sheet on screen a click takes the other side of a 100 mm wall, and nothing says so. On 23 real
drawings 2.3% of the line ends snapping offers (up to 12.2% on one sheet) are where nothing shows.

## Goal

On drawings from a CAD program at 1:100, every test measurement is within 0.1 mm, or ZPDF says how far
off it may be. Not a goal here: scales (step 2), DXF and arc lengths (3), scans (4).

## What it does

1. **Snaps only to what shows.** Lines are cut at the frames (clips) they are drawn in; the cut is a point
   to snap to, called a cut-off end. Lines under a later solid fill, white on blank paper, fully see-through
   or drawn only as a mask are left out. A cover on a layer counts only while that layer shows.
2. **Follows true curves.** A point "on" a circle, arc or curve is on the curve itself, not on one of the
   short pieces it is looked up by; likewise crossings and perpendiculars.
3. **Finds circles however they are drawn**: curves, or runs of short straight lines, in one path or many.
   The centre is fitted to all their points. Quadrants only where the arc is drawn. Circles close in size
   (pipe walls) stay apart. Nearly round ovals are not circles; an oval has a centre too.
4. **Prefers the nearest point.** What a click takes depends on how near each kind of point is, not first
   on its kind: a line's end 11 pixels off no longer beats the line under the pointer.
5. **Says when it is not sure.** If another point is under 6 pixels further from the pointer than the one
   taken, the hint says how many there are and how far apart in real units, the magnifier zooms until they
   are apart, and the measurement keeps "±" with a Check button that zooms in on that point. Tab (choosing
   by hand) settles it. A point placed freely is ± 1.5 pixels.
6. **Knows the file's own steps.** Many CAD programs write a PDF on a grid of 0.12 pt (600 dpi): 4 mm at
   1:100, 0.08" at 1/4" = 1', 0.16" at 1/8" = 1'. The list says so once, and ± is never smaller than that.
   Added after the user said lengths on house plans at those two scales are always off by fractions: with
   automatic rounding, a length is shown as the roundest one within a step of what was measured (whole
   inches, then 1/2, 1/4, 1/8; or 1 cm, 5 mm, 1 mm). AutoCAD cuts its points off instead of rounding them,
   so rounding to the nearest fraction can't mend it. Totals are made of the lengths shown.
7. **Lets the user choose how finely to round**: automatic (by the scale: 0.01 mm at full size, 0.1 mm to
   1:10, else 1 mm), or 1 cm to 0.01 mm, 1 to 1/64 inch, 1 to 4 decimals of a foot.

## Approaches

- **Work it out from the drawing's own steps (chosen).** Exact at any zoom and independent of what is on
  screen. Costs reading time on dense sheets, which has a budget (below).
- **Look at the pixels under the pointer.** Catches everything that hides a line, but only as exactly as the
  screen, and it can't find a cut-off end.
- **Let the server read the lines (pdfium).** One reader for app and tests, but slower, and it knows less
  about layers and clips.

## Constraints

- Coordinates are PDF points in the page's own space; saved measurements keep their format (`pts` pairs), so
  older versions read them. What a point may be off by is kept beside them.
- Reading 180,000 lines stays under half a second here; hidden-line work stops at a budget and then leaves
  the rest as before.
- Everything works without snapping: a failure never stops a measurement.

## Results

Clicked in the real app with a hand that shakes 4 pixels, on a known drawing at 1:100 (35 measurements per
run; whole sheet on screen, 100%, 300%, turned and cropped pages): every one within 0.1 mm or shown with
"±". Before, walls were off by 100 to 200 mm and thicknesses by up to 893 mm, and nothing said so.
Line ends where nothing shows: 1.1% (most of them inside thick lines or solid shapes), at worst 6.5%.
167,000 lines are read in 0.4 seconds.
On a house plan of known size on a 600 dpi grid, at 1/4" = 1' and 1/8" = 1': 47 of 48 lengths right at 250%
(25 before) and 43 at 100% (17 before), the others shown with "±". In a real set at 1/4" = 1', 104 of 106
printed dimensions come out as printed (37 before).
