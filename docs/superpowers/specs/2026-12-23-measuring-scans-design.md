# Measuring on scanned drawings

Step 4 of the measuring plan (right point, right scale, true curves, **scans**). Approved with the plan on
2026-12-23 ("go ahead with the plan", "Continue, we'll do one large release").

## Why

Old house plans are often scans: one big picture. The reader has nothing to snap to there, so every point is where
the hand put it, 1.5 screen pixels off at best. And paper that was copied or fed through a scanner is often a little
longer one way than the other, so a scale that is right for widths is wrong for heights.

## Goal

On a scan at 200 dpi or more, points land on the middle of the scanned line to within a quarter of its pixels
(0.1 pt), at any tilt, and one scale fits both ways of a stretched sheet.

## What it does

1. **Finds the lines in the picture** (`scanlines.py`): for a page that is mostly a picture and has next to no line
   work of its own. Straight lines at any angle; a line's middle from the grey values, over its whole length; filled
   walls by their two faces; ends that stop at another line go on to its middle, so corners are exact.
2. **The reader snaps to them** just as to a drawing's own lines: ends, crossings, middles, Tab, the magnifier, "±".
   Where the scan has recognised text, the scale is checked against the written dimensions too (step 2).
3. **Stretched sheets**: after the scale is set from a dimension one way, setting it from one the other way asks
   whether to keep both. Every length, area and angle then uses each for its own direction. Where the written
   dimensions show the stretch by themselves, it is used and said.

## Approaches

- **On the PC with numpy, from the page's own picture (chosen).** Nothing new to install, works on the whole sheet
  once, and everything the reader does with lines works at once.
- **In the browser around the pointer.** No waiting, but no ends or crossings further away, and none of the checks.
- **A line-finding library (OpenCV).** 60 MB more to install for one function.

## Constraints

- What isn't surely a line isn't snapped to: letters, dots, hatching too fine to tell apart.
- A sheet of 36 x 24 inches at 200 dpi within about 5 seconds, in the background; the reader says that it's reading.
- `numpy` and `pypdfium2` only.

## Results

Real drawings made into scans (200 dpi, blurred, noisy, JPEG, tilted), against their own line work:

- **Where the lines are:** 0.01 to 0.07 pixels off in the middle of the range on nine of ten pages (the tenth has pairs of
  lines closer than a pixel, and a scan shows one line there). Corners of a drawn room: 0.02 to 0.2 pixels, at tilts
  up to 8 degrees and 150 to 300 dpi.
- **What is found:** 91 to 97% of the length of the lines on seven of the ten pages. On the other three (55 to 84%) most of
  what's missing are the outlines of thick strokes, solid arrows and lines closer together than a pixel.
- **Sizes:** the 111 printed dimensions on 44 pages of a real 1/4" = 1'-0" set, scanned with a tilt up to 0.9 degrees and up
  to 0.8% stretch. By hand (up to 2 screen pixels off at 200%): 20 within 1/8", 66 within 1/2". Snapped, with one scale:
  60 and 86. With the stretch put right: 92 and 110. (For 88 of these the known stretch was used, for the other 23
  the one that two dimensions of the page gave.)
- **Time:** 0.1 to 1.3 s a page; the worst made-up picture (38 million pixels of soft noise) 8 s.

Found on the way: a scale set by hand was kept under the PDF's identifier, which sheets made in the same second share.
It's now kept with a name made from the whole content.

Not done: circles and arcs on scans (only straight lines), and dimensions written upright don't take part in the check
when ZPDF's own text recognition made the text, as it doesn't read them. A stretch is then set from two dimensions.
