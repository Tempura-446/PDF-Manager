# Measuring, step 3: true curves

Step 3 of the four approved on 2026-12-23; part of the one large release.

## Why

Circles, arcs and ellipses become many-sided polygons on the way from DXF to PDF: a circle loses 0.28% of its
area, an ellipse 1.12%, a slot 0.52%. On the way back they fall apart into loose lines. In the reader there is
no way to measure along a curve: a curved wall has to be clicked as a row of short straight lines.

## Goal

A curve stays the same curve in both directions, to within 0.01% in length and area, and the reader measures
along the drawing's curves exactly.

## What it does

1. **DXF to PDF**: circles, arcs, ellipses, splines and the round corners of polylines are drawn as real curves.
   Also put right on the way: mirrored blocks, blocks inside blocks, hatch patterns (a solid block before),
   holes in hatches, and where text goes and how big it is.
2. **PDF to DXF**: a circle becomes a CIRCLE, an arc one ARC, an ellipse an ELLIPSE, a run of lines and arcs one
   polyline with its bulges, other curves one SPLINE. Also when the drawing program wrote the circle as many
   short lines. Turned pages come out upright.
3. **The reader**: with Path and Area, two points on the same circle or arc of the drawing are joined along it.
   The button Curves (or the C key) turns that off; the length and the area are worked out from the circle, not
   from pieces. The CSV, the Excel file and Into PDF have the same values.

## Approaches

- **Recognise circles by fitting (chosen)**, as the reader does since step 1, now also in PDF to DXF.
- **Draw polygons with more sides.** Smaller error, but never a circle again on the way back.
- **A separate Arc tool in the reader** (three clicks). Needs the right three points; the drawing has them already.

## Constraints

- What can't be recognised for sure stays as it was: lines and curves, never a wrong circle.
- `ezdxf` and `numpy` only (both there already).

## Results

- Through DXF, PDF and DXF again (radius 2 m at 1:50): a circle's area +0.0012% (was -0.28%, as a polygon), a slot
  +0.0013% (fell apart), an ellipse +0.0016% (fell apart). `tests/test_true_curves.py`.
- Added while testing with real sheets: dashes both ways, invisible text on a layer that is off, the PDF's own unit.
- The reader, on the first three pages of 109 public drawings: of 4,535 arcs, 4,442 are followed from end to end. 31
  have their straight line drawn as well and stay straight; the other 62 are partly hidden or nearly flat. Ten are
  given another radius (2-6% off for eight small ones on a coarse grid, which those points allow). Of 22,608 straight
  lines, 3 come out bent, by 0.01 pt. 0.1 ms for a line on average, under 30 ms at worst.
- Not done: along ellipses and free curves in the reader (they are measured straight from point to point, as before).
