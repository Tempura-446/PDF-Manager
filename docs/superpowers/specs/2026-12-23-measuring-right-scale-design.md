# Measuring, step 2: the right scale

Step 2 of the four approved on 2026-12-23. The user measures house plans at 1/4" = 1' and 1/8" = 1'.
All four steps go out in one release ("Continue, we'll do one large release").

## Why

A scale that is a little off makes every length a little off, and nothing shows it. Sheets get printed to fit
the paper, or at half size, while the title block still says 1/4" = 1'. A sheet with a plan at 1:100 and two
details at 1:20 is read as 1:20 throughout. Several usual ways to write a scale aren't read at all.

## Goal

The scale a length is measured with agrees with the dimensions written on the sheet, or ZPDF says it couldn't
check. When it corrects a scale it says so, and by how much.

## What it does

1. **Reads the written dimensions**: 12'-6 1/2", 9", 3.6 m, 3600 mm, and bare numbers when the sheet's scale
   says which unit makes sense. Also AutoCAD's SHX lettering, which PDFs carry as hidden notes.
2. **Finds the line each belongs to**: parallel to the text and next to it, or broken by it. Its ends are where
   extension lines or ticks cross it, with the text about in the middle.
3. **Lets them vote.** Real length over paper length is the same for every dimension drawn to scale. The scale
   most agree on wins when at least four do and nothing else comes near; dimensions with a typed-over text
   or lines crossing by chance fall away by themselves.
4. **Compares**:
   - the same as the sheet's scale: "checked against 14 dimensions";
   - different: the dimensions win over a scale read from the sheet's text or stored in the PDF. The label
     says `1/4" = 1'-0" at 97%`. A scale set by hand is never changed: ZPDF says so and offers it;
   - no scale on the sheet: the dimensions give it;
   - too few dimensions: "not checked", as now.
5. **Several scales on a sheet.** Views (groups of lines with room around them) get their own scale: from their
   dimensions, else from the scale written under them. A measurement uses its view's scale, and the list shows it.
6. **Reads more ways to write a scale**: 1:1, 2:1, 1:2.5, 1" = 20'-0", 1/4":1'-0", M 1:50, not to scale.

## Approaches

- **Dimensions against their own lines (chosen).** Exact, says how sure it is, needs nothing from the user.
- **Only ask for one known length** ("From a dimension" today). Stays, for sheets without readable dimensions.
- **Compare the paper with standard sizes.** Says a sheet was shrunk, not by how much on the drawing.

## Constraints

- In the reader (`static/dimensions.js`, plain ES module, no new dependency), worked out once per page when its
  lines are read, in under 0.2 s for a dense sheet.
- A wrong correction is worse than none: on real drawings no wrong scale may come out.

## Results

- The real 1/4" and 1/8" house set (46 pages, most with two written dimensions): all 46 pages confirmed. The same
  set printed at 97%: 4 pages corrected (four dimensions or more) and 36 more warned about; at 64.66%: 5 and 37.
  Before: nothing said on any page, and every length 3% or 35% short.
- 80 other public PDFs with drawings: no wrong scale. Three sheets without a written scale got theirs: 1/2" = 1'-0" (13
  dimensions, with a detail that is really 1:20), 1" = 10' (8) and 1" = 200' (285).
- Bare numbers can be millimetres or centimetres; 1:20 details in millimetres look like a 1:200 sheet in
  centimetres. A sheet is only corrected by them when millimetres can't be meant.
- Time: 3 to 70 ms a sheet; 0.1 to 0.5 s for a survey map with 557 dimensions.
