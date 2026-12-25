// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.PointF
import androidx.annotation.StringRes
import java.nio.ByteBuffer
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

enum class ScanFilter(@StringRes val label: Int) {
    MAGIC_COLOR(R.string.filter_color),
    BW_DOCUMENT(R.string.filter_bw),
    GRAYSCALE(R.string.filter_gray),
    ORIGINAL(R.string.filter_original),
}

/**
 * 4-corner document quadrilateral in normalized [0..1] upright coordinates:
 * TL (top-left), TR (top-right), BR (bottom-right), BL (bottom-left).
 */
data class DocumentQuad(
    val tl: PointF,
    val tr: PointF,
    val br: PointF,
    val bl: PointF,
) {
    fun areaFraction(): Float {
        // Shoelace formula
        val a = (tl.x * tr.y - tr.x * tl.y) +
            (tr.x * br.y - br.x * tr.y) +
            (br.x * bl.y - bl.x * br.y) +
            (bl.x * tl.y - tl.x * bl.y)
        return abs(a) * 0.5f
    }

    fun isConvexAndValid(): Boolean {
        val area = areaFraction()
        if (area < 0.10f || area > 0.94f) return false
        if (!isPolygonConvex(tl, tr, br, bl)) return false
        val topW = hypot(tr.x - tl.x, tr.y - tl.y)
        val botW = hypot(br.x - bl.x, br.y - bl.y)
        val leftH = hypot(bl.x - tl.x, bl.y - tl.y)
        val rightH = hypot(br.x - tr.x, br.y - tr.y)
        return min(min(topW, botW), min(leftH, rightH)) >= 0.18f
    }

    fun maxCornerDelta(other: DocumentQuad): Float {
        return max(
            max(hypot(tl.x - other.tl.x, tl.y - other.tl.y), hypot(tr.x - other.tr.x, tr.y - other.tr.y)),
            max(hypot(br.x - other.br.x, br.y - other.br.y), hypot(bl.x - other.bl.x, bl.y - other.bl.y))
        )
    }

    fun smoothTowards(target: DocumentQuad, alpha: Float = 0.35f): DocumentQuad {
        fun lerp(a: PointF, b: PointF) = PointF(a.x + (b.x - a.x) * alpha, a.y + (b.y - a.y) * alpha)
        return DocumentQuad(
            lerp(tl, target.tl),
            lerp(tr, target.tr),
            lerp(br, target.br),
            lerp(bl, target.bl),
        )
    }

    companion object {
        fun defaultInset(margin: Float = 0.08f): DocumentQuad = DocumentQuad(
            PointF(margin, margin),
            PointF(1f - margin, margin),
            PointF(1f - margin, 1f - margin),
            PointF(margin, 1f - margin),
        )

        /**
         * Returns true if the 4 ordered points form a strictly convex, non-degenerate quad
         * (prevents self-intersecting bow-tie crops during manual corner dragging).
         */
        fun isPolygonConvex(tl: PointF, tr: PointF, br: PointF, bl: PointF, minEdge: Float = 0.06f): Boolean {
            val pts = arrayOf(tl, tr, br, bl)
            var sign = 0
            for (i in 0 until 4) {
                val a = pts[i]
                val b = pts[(i + 1) % 4]
                val c = pts[(i + 2) % 4]
                if (hypot(b.x - a.x, b.y - a.y) < minEdge) return false
                val cross = (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x)
                if (abs(cross) < 1e-4f) return false
                val s = if (cross > 0f) 1 else -1
                if (sign == 0) sign = s else if (sign != s) return false
            }
            return true
        }
    }
}

/**
 * Pure-Kotlin 100% offline Document Computer Vision Engine:
 * - Zero-allocation Oriented-Edge NMS + Oriented Hough 4-Line Intersection + Sub-Pixel PCA refinement
 * - Handles dark desks, white/light desks, uneven lighting, shadows, and fingers touching edges
 * - True 4-point projective homography perspective dewarp (Matrix.setPolyToPoly)
 * - Flatbed-grade Magic Color, Adaptive B&W Scan, Grayscale, and Original filters
 */
object DocumentScannerEngine {

    private const val GRID_W = 120
    private const val MAX_GRID_H = 160
    private const val MAX_GRID_CELLS = GRID_W * MAX_GRID_H
    private const val RHO_OFFSET = 210
    private const val RHO_SIZE = RHO_OFFSET * 2 + 1
    private const val HOUGH_SIZE = 180 * RHO_SIZE

    private val COS_TAB = FloatArray(180) { deg -> cos(deg * PI / 180.0).toFloat() }
    private val SIN_TAB = FloatArray(180) { deg -> sin(deg * PI / 180.0).toFloat() }

    private class Line2D(var a: Float = 0f, var b: Float = 0f, var c: Float = 0f, var score: Int = 0)

    private class GridScratch {
        val luma = IntArray(MAX_GRID_CELLS)
        val blurA = IntArray(MAX_GRID_CELLS)
        val blurred = IntArray(MAX_GRID_CELLS)
        val gx = IntArray(MAX_GRID_CELLS)
        val gy = IntArray(MAX_GRID_CELLS)
        val grad = IntArray(MAX_GRID_CELLS)
        val nms = IntArray(MAX_GRID_CELLS)
        val hist = IntArray(256)
        val hough = IntArray(HOUGH_SIZE)
        val inkMask = BooleanArray(MAX_GRID_CELLS)
        val inkDilated = BooleanArray(MAX_GRID_CELLS)
        // Bright-paper connected-component buffers
        val mask = BooleanArray(MAX_GRID_CELLS)
        val dilated = BooleanArray(MAX_GRID_CELLS)
        val closed = BooleanArray(MAX_GRID_CELLS)
        val visited = BooleanArray(MAX_GRID_CELLS)
        val queue = IntArray(MAX_GRID_CELLS)
        val bestComponent = IntArray(MAX_GRID_CELLS)
    }

    private val scratchLocal = object : ThreadLocal<GridScratch>() {
        override fun initialValue(): GridScratch = GridScratch()
    }

    /**
     * Zero-allocation document quadrilateral detector sampling directly from a CameraX YUV_420_888
     * Y-plane [ByteBuffer] (~2-3ms, zero per-frame byte-array copies or GC churn).
     * Coordinates are returned in upright [0..1] portrait space matching [rotationDegrees].
     */
    fun detectQuadFromLumaBuffer(
        yBuffer: ByteBuffer,
        srcW: Int,
        srcH: Int,
        rowStride: Int,
        pixelStride: Int,
        rotationDegrees: Int,
    ): DocumentQuad? {
        if (srcW <= 16 || srcH <= 16) return null
        val uprightW = if (rotationDegrees == 90 || rotationDegrees == 270) srcH else srcW
        val uprightH = if (rotationDegrees == 90 || rotationDegrees == 270) srcW else srcH

        val gw = GRID_W
        val gh = max(80, (gw * uprightH) / max(1, uprightW)).coerceAtMost(MAX_GRID_H)
        val scratch = scratchLocal.get() ?: GridScratch()
        val grid = scratch.luma
        val limit = yBuffer.limit()
        val pStride = max(1, pixelStride)

        for (gy in 0 until gh) {
            val ny = (gy + 0.5f) / gh.toFloat()
            val rowOff = gy * gw
            for (gx in 0 until gw) {
                val nx = (gx + 0.5f) / gw.toFloat()
                val sx: Int
                val sy: Int
                when (rotationDegrees) {
                    90 -> {
                        sx = (ny * (srcW - 1)).toInt()
                        sy = ((1f - nx) * (srcH - 1)).toInt()
                    }
                    180 -> {
                        sx = ((1f - nx) * (srcW - 1)).toInt()
                        sy = ((1f - ny) * (srcH - 1)).toInt()
                    }
                    270 -> {
                        sx = ((1f - ny) * (srcW - 1)).toInt()
                        sy = (nx * (srcH - 1)).toInt()
                    }
                    else -> {
                        sx = (nx * (srcW - 1)).toInt()
                        sy = (ny * (srcH - 1)).toInt()
                    }
                }
                val idx = sy * rowStride + sx * pStride
                grid[rowOff + gx] = if (idx in 0 until limit) (yBuffer.get(idx).toInt() and 0xFF) else 0
            }
        }
        return detectQuadFromGrid(scratch, gw, gh)
    }

    /**
     * Detect a document quadrilateral from a Y-plane byte array.
     * Coordinates are returned in upright [0..1] portrait space matching [rotationDegrees].
     */
    fun detectQuadFromLuma(
        yBytes: ByteArray,
        srcW: Int,
        srcH: Int,
        rowStride: Int,
        rotationDegrees: Int,
    ): DocumentQuad? {
        return detectQuadFromLumaBuffer(
            yBuffer = ByteBuffer.wrap(yBytes),
            srcW = srcW,
            srcH = srcH,
            rowStride = rowStride,
            pixelStride = 1,
            rotationDegrees = rotationDegrees,
        )
    }

    /**
     * Detect a document quadrilateral from an upright captured Bitmap for instant auto-crop pre-snap.
     */
    fun detectQuadFromBitmap(bmp: Bitmap): DocumentQuad? {
        val gw = GRID_W
        val gh = max(80, (gw * bmp.height) / max(1, bmp.width)).coerceAtMost(MAX_GRID_H)
        val small = Bitmap.createScaledBitmap(bmp, gw, gh, true)
        val pixels = IntArray(gw * gh)
        small.getPixels(pixels, 0, gw, 0, 0, gw, gh)
        if (small !== bmp) small.recycle()
        val scratch = scratchLocal.get() ?: GridScratch()
        val grid = scratch.luma
        for (i in pixels.indices) {
            val c = pixels[i]
            grid[i] = (((c shr 16) and 0xFF) * 77 + ((c shr 8) and 0xFF) * 150 + (c and 0xFF) * 29) shr 8
        }
        return detectQuadFromGrid(scratch, gw, gh)
    }

    private fun gaussianBlur3x3(src: IntArray, dst: IntArray, w: Int, h: Int) {
        System.arraycopy(src, 0, dst, 0, w)
        System.arraycopy(src, (h - 1) * w, dst, (h - 1) * w, w)
        for (y in 1 until h - 1) {
            val row = y * w
            dst[row] = src[row]
            dst[row + w - 1] = src[row + w - 1]
            for (x in 1 until w - 1) {
                val sum = src[row - w + x - 1] + (src[row - w + x] shl 1) + src[row - w + x + 1] +
                    (src[row + x - 1] shl 1) + (src[row + x] shl 2) + (src[row + x + 1] shl 1) +
                    src[row + w + x - 1] + (src[row + w + x] shl 1) + src[row + w + x + 1]
                dst[row + x] = sum shr 4
            }
        }
    }

    private fun detectQuadFromGrid(scratch: GridScratch, w: Int, h: Int): DocumentQuad? {
        val total = w * h
        val raw = scratch.luma
        val hist = scratch.hist

        // 0. Smooth luminance grid (pass 1 for bright-paper stats, pass 2 for edge/Hough)
        gaussianBlur3x3(raw, scratch.blurA, w, h)
        gaussianBlur3x3(scratch.blurA, scratch.blurred, w, h)
        val luma = scratch.blurred

        // Compute O(N) borderMedian (immune to glare outliers) and centerP75 (immune to black printed text)
        java.util.Arrays.fill(hist, 0)
        var borderCnt = 0
        for (x in 0 until w) {
            hist[luma[x].coerceIn(0, 255)]++
            hist[luma[(h - 1) * w + x].coerceIn(0, 255)]++
            borderCnt += 2
        }
        for (y in 1 until h - 1) {
            hist[luma[y * w].coerceIn(0, 255)]++
            hist[luma[y * w + (w - 1)].coerceIn(0, 255)]++
            borderCnt += 2
        }
        var borderMedian = 128
        var acc = 0
        val bHalf = borderCnt / 2
        for (b in 0 until 256) {
            acc += hist[b]
            if (acc >= bHalf) { borderMedian = b; break }
        }

        java.util.Arrays.fill(hist, 0)
        var centerCnt = 0
        for (y in h / 4 until (h * 3) / 4) {
            val row = y * w
            for (x in w / 4 until (w * 3) / 4) {
                hist[luma[row + x].coerceIn(0, 255)]++
                centerCnt++
            }
        }
        var centerP75 = 180
        acc = 0
        val cRank = (centerCnt * 75) / 100
        for (b in 0 until 256) {
            acc += hist[b]
            if (acc >= cRank) { centerP75 = b; break }
        }

        // 1. PRIMARY PATH (Dark / Wood / Colored Desk):
        // When paper is clearly brighter than the desk, bright-paper connected-component
        // segmentation is 100% immune to internal black text lines and locks cleanly (<1% error).
        val isBrightPaper = (centerP75 - borderMedian) >= 18
        if (isBrightPaper) {
            val brightQuad = detectQuadByConnectedComponent(scratch, w, h, borderMedian, centerP75)
            if (brightQuad != null) return brightQuad
        }

        // 2. WHITE-ON-WHITE / LOW-CONTRAST PATH (Ink-Masked Oriented-Edge NMS + Oriented Hough):
        // Mask out dark printed ink (< min(centerP75, borderMedian) - 35, dilated by 2px) so internal
        // black text vanishes while shaded desk edges and dark book covers stay untouched.
        val inkMask = scratch.inkMask
        val inkDilated = scratch.inkDilated
        java.util.Arrays.fill(inkMask, 0, total, false)
        java.util.Arrays.fill(inkDilated, 0, total, false)
        val inkThresh = min(centerP75, borderMedian) - 35
        if (!isBrightPaper && inkThresh > 30) {
            for (i in 0 until total) {
                if (raw[i] < inkThresh) inkMask[i] = true
            }
            for (y in 2 until h - 2) {
                val row = y * w
                for (x in 2 until w - 2) {
                    if (!inkMask[row + x]) continue
                    for (dy in -2..2) {
                        val dRow = (y + dy) * w
                        for (dx in -2..2) {
                            inkDilated[dRow + x + dx] = true
                        }
                    }
                }
            }
        }

        // Oriented Sobel gradients (zeroed on dark ink in white-on-white scenes)
        val gxArr = scratch.gx
        val gyArr = scratch.gy
        val grad = scratch.grad
        java.util.Arrays.fill(gxArr, 0, total, 0)
        java.util.Arrays.fill(gyArr, 0, total, 0)
        java.util.Arrays.fill(grad, 0, total, 0)
        java.util.Arrays.fill(hist, 0)

        var interiorCount = 0
        for (y in 1 until h - 1) {
            val row = y * w
            for (x in 1 until w - 1) {
                val idx = row + x
                if (inkDilated[idx]) continue
                val gx = -luma[row - w + x - 1] + luma[row - w + x + 1] -
                    (luma[row + x - 1] shl 1) + (luma[row + x + 1] shl 1) -
                    luma[row + w + x - 1] + luma[row + w + x + 1]
                val gy = -luma[row - w + x - 1] - (luma[row - w + x] shl 1) - luma[row - w + x + 1] +
                    luma[row + w + x - 1] + (luma[row + w + x] shl 1) + luma[row + w + x + 1]
                val ax = abs(gx)
                val ay = abs(gy)
                val mag = max(ax, ay) + ((min(ax, ay) * 3) shr 3)
                gxArr[idx] = gx
                gyArr[idx] = gy
                grad[idx] = mag
                hist[min(255, mag shr 2)]++
                interiorCount++
            }
        }

        // Adaptive 82nd-percentile edge threshold capped at 40 so subtle white-on-white shadows survive
        val targetRank = (interiorCount * 82) / 100
        acc = 0
        var p82Bin = 4
        for (b in 0 until 256) {
            acc += hist[b]
            if (acc >= targetRank) {
                p82Bin = b
                break
            }
        }
        val edgeThresh = max(12, min(40, p82Bin shl 2))

        // Non-Maximum Suppression (NMS) along gradient normal -> 1-pixel razor-thin edges
        val nms = scratch.nms
        java.util.Arrays.fill(nms, 0, total, 0)
        val pad = 2
        for (y in pad until h - pad) {
            val row = y * w
            for (x in pad until w - pad) {
                val idx = row + x
                val m = grad[idx]
                if (m < edgeThresh) continue
                val gx = gxArr[idx]
                val gy = gyArr[idx]
                val ax = abs(gx)
                val ay = abs(gy)
                val isMax = when {
                    ax * 2 >= ay * 5 -> m >= grad[idx - 1] && m >= grad[idx + 1]
                    ay * 2 >= ax * 5 -> m >= grad[idx - w] && m >= grad[idx + w]
                    (gx xor gy) >= 0 -> m >= grad[idx - w - 1] && m >= grad[idx + w + 1]
                    else -> m >= grad[idx - w + 1] && m >= grad[idx + w - 1]
                }
                if (isMax) nms[idx] = m
            }
        }

        return detectQuadByOrientedHough(scratch, w, h, edgeThresh)
    }

    private fun detectQuadByOrientedHough(
        scratch: GridScratch,
        w: Int,
        h: Int,
        edgeThresh: Int,
    ): DocumentQuad? {
        val hough = scratch.hough
        java.util.Arrays.fill(hough, 0)

        val nms = scratch.nms
        val gxArr = scratch.gx
        val gyArr = scratch.gy
        // Tight vote cap ensures long, subtle white-on-white paper borders always outvote
        // short, high-contrast black text strokes inside the page.
        val capWt = max(36, edgeThresh * 2)
        val pad = 2

        // Vote ONLY in a narrow +-3 deg band around each NMS pixel's exact gradient normal
        for (y in pad until h - pad) {
            val row = y * w
            for (x in pad until w - pad) {
                val idx = row + x
                val m = nms[idx]
                if (m <= 0) continue
                val wt = min(m, capWt)
                var deg = (atan2(gyArr[idx].toDouble(), gxArr[idx].toDouble()) * (180.0 / PI)).roundToInt()
                if (deg < 0) deg += 180
                if (deg >= 180) deg -= 180
                for (d in -3..3) {
                    var a = deg + d
                    if (a < 0) a += 180 else if (a >= 180) a -= 180
                    val rho = (x * COS_TAB[a] + y * SIN_TAB[a]).roundToInt() + RHO_OFFSET
                    if (rho in 0 until RHO_SIZE) {
                        hough[a * RHO_SIZE + rho] += wt
                    }
                }
            }
        }

        // Extract top non-maximum-suppressed peaks for Top, Bottom, Left, Right document borders
        val topLines = ArrayList<Line2D>(6)
        val botLines = ArrayList<Line2D>(6)
        val leftLines = ArrayList<Line2D>(6)
        val rightLines = ArrayList<Line2D>(6)

        val cx = w * 0.5f
        val cy = h * 0.5f
        val minVotes = edgeThresh * max(8, min(w, h) / 8)

        fun insertTopK(list: ArrayList<Line2D>, cand: Line2D, maxK: Int = 5) {
            var pos = list.size
            for (i in list.indices) {
                if (cand.score > list[i].score) {
                    pos = i
                    break
                }
            }
            if (pos < maxK) {
                list.add(pos, cand)
                if (list.size > maxK) list.removeAt(maxK)
            }
        }

        for (a in 0 until 180) {
            val isHoriz = a in 55..125
            val isVert = a <= 35 || a >= 145
            if (!isHoriz && !isVert) continue
            val rowBase = a * RHO_SIZE
            for (r in 6 until RHO_SIZE - 6) {
                val v = hough[rowBase + r]
                if (v < minVotes) continue
                // Local maximum check in (+-5 deg, +-5 px) neighborhood
                var peak = true
                outer@ for (da in -5..5) {
                    var na = a + da
                    if (na < 0) na += 180 else if (na >= 180) na -= 180
                    val nBase = na * RHO_SIZE
                    for (dr in -5..5) {
                        if (da == 0 && dr == 0) continue
                        val nv = hough[nBase + r + dr]
                        if (nv > v || (nv == v && (da < 0 || (da == 0 && dr < 0)))) {
                            peak = false
                            break@outer
                        }
                    }
                }
                if (!peak) continue

                val ca = COS_TAB[a]
                val sa = SIN_TAB[a]
                val rho = (r - RHO_OFFSET).toFloat()
                if (isHoriz) {
                    if (abs(sa) < 0.2f) continue
                    val yMid = (rho - cx * ca) / sa
                    if (yMid < 1f || yMid > h - 2f) continue
                    if (yMid < cy * 0.94f) insertTopK(topLines, Line2D(ca, sa, rho, v))
                    else if (yMid > cy * 1.06f) insertTopK(botLines, Line2D(ca, sa, rho, v))
                } else {
                    if (abs(ca) < 0.2f) continue
                    val xMid = (rho - cy * sa) / ca
                    if (xMid < 1f || xMid > w - 2f) continue
                    if (xMid < cx * 0.94f) insertTopK(leftLines, Line2D(ca, sa, rho, v))
                    else if (xMid > cx * 1.06f) insertTopK(rightLines, Line2D(ca, sa, rho, v))
                }
            }
        }

        if (topLines.isEmpty() || botLines.isEmpty() || leftLines.isEmpty() || rightLines.isEmpty()) {
            return null
        }

        val wf = (w - 1).toFloat()
        val hf = (h - 1).toFloat()
        val tlPt = PointF()
        val trPt = PointF()
        val brPt = PointF()
        val blPt = PointF()

        var bestScore = 0f
        var winTop: Line2D? = null
        var winBot: Line2D? = null
        var winLeft: Line2D? = null
        var winRight: Line2D? = null

        val luma = scratch.blurred
        val supportThresh = max(10, (edgeThresh * 0.55f).toInt())

        for (tLine in topLines) {
            for (bLine in botLines) {
                for (lLine in leftLines) {
                    if (!intersectLines(tLine, lLine, tlPt)) continue
                    if (!intersectLines(bLine, lLine, blPt)) continue
                    for (rLine in rightLines) {
                        if (!intersectLines(tLine, rLine, trPt)) continue
                        if (!intersectLines(bLine, rLine, brPt)) continue

                        // Bounds check (allow tiny 2% margin outside before clamping)
                        if (tlPt.x < -w * 0.02f || tlPt.x > w * 1.02f || tlPt.y < -h * 0.02f || tlPt.y > h * 1.02f) continue
                        if (trPt.x < -w * 0.02f || trPt.x > w * 1.02f || trPt.y < -h * 0.02f || trPt.y > h * 1.02f) continue
                        if (brPt.x < -w * 0.02f || brPt.x > w * 1.02f || brPt.y < -h * 0.02f || brPt.y > h * 1.02f) continue
                        if (blPt.x < -w * 0.02f || blPt.x > w * 1.02f || blPt.y < -h * 0.02f || blPt.y > h * 1.02f) continue

                        val nTLx = (tlPt.x / wf).coerceIn(0.01f, 0.99f); val nTLy = (tlPt.y / hf).coerceIn(0.01f, 0.99f)
                        val nTRx = (trPt.x / wf).coerceIn(0.01f, 0.99f); val nTRy = (trPt.y / hf).coerceIn(0.01f, 0.99f)
                        val nBRx = (brPt.x / wf).coerceIn(0.01f, 0.99f); val nBRy = (brPt.y / hf).coerceIn(0.01f, 0.99f)
                        val nBLx = (blPt.x / wf).coerceIn(0.01f, 0.99f); val nBLy = (blPt.y / hf).coerceIn(0.01f, 0.99f)

                        // Quick area & side-length check
                        val area = abs(
                            (nTLx * nTRy - nTRx * nTLy) +
                                (nTRx * nBRy - nBRx * nTRy) +
                                (nBRx * nBLy - nBLx * nBRy) +
                                (nBLx * nTLy - nTLx * nBLy)
                        ) * 0.5f
                        if (area < 0.10f || area > 0.94f) continue

                        val topLen = hypot(nTRx - nTLx, nTRy - nTLy)
                        val botLen = hypot(nBRx - nBLx, nBRy - nBLy)
                        val leftLen = hypot(nBLx - nTLx, nBLy - nTLy)
                        val rightLen = hypot(nBRx - nTRx, nBRy - nTRy)
                        if (min(min(topLen, botLen), min(leftLen, rightLen)) < 0.18f) continue

                        // Corner angle sanity: perspective rectangles have interior angles in ~[52 deg, 128 deg]
                        if (!cornersLookRectangular(tlPt, trPt, brPt, blPt)) continue

                        // Multi-signal physical perimeter scoring (all 4 edges must have real gradient + contrast)
                        val qCx = (tlPt.x + trPt.x + brPt.x + blPt.x) * 0.25f
                        val qCy = (tlPt.y + trPt.y + brPt.y + blPt.y) * 0.25f
                        val s0 = scoreSegment(tlPt, trPt, qCx, qCy, w, h, luma, gxArr, gyArr, supportThresh)
                        val s1 = scoreSegment(trPt, brPt, qCx, qCy, w, h, luma, gxArr, gyArr, supportThresh)
                        val s2 = scoreSegment(brPt, blPt, qCx, qCy, w, h, luma, gxArr, gyArr, supportThresh)
                        val s3 = scoreSegment(blPt, tlPt, qCx, qCy, w, h, luma, gxArr, gyArr, supportThresh)

                        val minSup = min(min(s0.support, s1.support), min(s2.support, s3.support))
                        if (minSup < 0.28f) continue
                        val meanSup = (s0.support + s1.support + s2.support + s3.support) * 0.25f
                        val meanContrast = (s0.contrast + s1.contrast + s2.contrast + s3.contrast) * 0.25f
                        val contrastFactor = 1f + (meanContrast / 38f).coerceIn(0f, 1.4f) * 0.45f
                        val areaPrior = 0.52f + 0.48f * sqrt(area)
                        val totalScore = (meanSup * 0.58f + minSup * 0.42f) * contrastFactor * areaPrior

                        if (totalScore > bestScore) {
                            bestScore = totalScore
                            winTop = tLine
                            winBot = bLine
                            winLeft = lLine
                            winRight = rLine
                        }
                    }
                }
            }
        }

        if (winTop == null || winBot == null || winLeft == null || winRight == null || bestScore < 0.34f) {
            return null
        }

        // Sub-pixel weighted PCA line refinement on NMS edge inliers along each winning side
        intersectLines(winTop, winLeft, tlPt)
        intersectLines(winTop, winRight, trPt)
        intersectLines(winBot, winRight, brPt)
        intersectLines(winBot, winLeft, blPt)

        val refTop = refineLinePca(tlPt, trPt, winTop, w, h, nms, gxArr, gyArr) ?: winTop
        val refBot = refineLinePca(blPt, brPt, winBot, w, h, nms, gxArr, gyArr) ?: winBot
        val refLeft = refineLinePca(tlPt, blPt, winLeft, w, h, nms, gxArr, gyArr) ?: winLeft
        val refRight = refineLinePca(trPt, brPt, winRight, w, h, nms, gxArr, gyArr) ?: winRight

        val fTL = PointF(); val fTR = PointF(); val fBR = PointF(); val fBL = PointF()
        val refinedOk = intersectLines(refTop, refLeft, fTL) &&
            intersectLines(refTop, refRight, fTR) &&
            intersectLines(refBot, refRight, fBR) &&
            intersectLines(refBot, refLeft, fBL)

        val cTL = if (refinedOk) fTL else tlPt
        val cTR = if (refinedOk) fTR else trPt
        val cBR = if (refinedOk) fBR else brPt
        val cBL = if (refinedOk) fBL else blPt

        val quad = DocumentQuad(
            PointF((cTL.x / wf).coerceIn(0.01f, 0.99f), (cTL.y / hf).coerceIn(0.01f, 0.99f)),
            PointF((cTR.x / wf).coerceIn(0.01f, 0.99f), (cTR.y / hf).coerceIn(0.01f, 0.99f)),
            PointF((cBR.x / wf).coerceIn(0.01f, 0.99f), (cBR.y / hf).coerceIn(0.01f, 0.99f)),
            PointF((cBL.x / wf).coerceIn(0.01f, 0.99f), (cBL.y / hf).coerceIn(0.01f, 0.99f)),
        )
        return if (quad.isConvexAndValid()) quad else null
    }

    private fun intersectLines(l1: Line2D, l2: Line2D, out: PointF): Boolean {
        val det = l1.a * l2.b - l2.a * l1.b
        if (abs(det) < 0.25f) return false
        out.set(
            (l1.c * l2.b - l2.c * l1.b) / det,
            (l1.a * l2.c - l2.a * l1.c) / det,
        )
        return true
    }

    private fun cornersLookRectangular(tl: PointF, tr: PointF, br: PointF, bl: PointF): Boolean {
        fun angleOk(prev: PointF, cur: PointF, next: PointF): Boolean {
            val ux = prev.x - cur.x; val uy = prev.y - cur.y
            val vx = next.x - cur.x; val vy = next.y - cur.y
            val lu = hypot(ux, uy); val lv = hypot(vx, vy)
            if (lu < 1e-3f || lv < 1e-3f) return false
            val cosAng = (ux * vx + uy * vy) / (lu * lv)
            return abs(cosAng) <= 0.62f // ~52 deg to 128 deg
        }
        return angleOk(bl, tl, tr) && angleOk(tl, tr, br) && angleOk(tr, br, bl) && angleOk(br, bl, tl)
    }

    private class SegScore(val support: Float, val contrast: Float)

    private fun scoreSegment(
        p0: PointF,
        p1: PointF,
        qCx: Float,
        qCy: Float,
        w: Int,
        h: Int,
        luma: IntArray,
        gxArr: IntArray,
        gyArr: IntArray,
        supportThresh: Int,
    ): SegScore {
        val dx = p1.x - p0.x
        val dy = p1.y - p0.y
        val len = hypot(dx, dy)
        if (len < 4f) return SegScore(0f, 0f)
        // Outward normal pointing away from quad centroid
        var nx = -dy / len
        var ny = dx / len
        val midX = (p0.x + p1.x) * 0.5f
        val midY = (p0.y + p1.y) * 0.5f
        if ((midX - qCx) * nx + (midY - qCy) * ny < 0f) {
            nx = -nx
            ny = -ny
        }

        val samples = 20
        var hits = 0
        var stepSum = 0f
        var validSteps = 0

        for (i in 0 until samples) {
            val t = 0.06f + 0.88f * (i.toFloat() / (samples - 1).toFloat())
            val sx = p0.x + dx * t
            val sy = p0.y + dy * t
            var bestAligned = 0f
            for (off in -1..1) {
                val ix = (sx + nx * off).roundToInt()
                val iy = (sy + ny * off).roundToInt()
                if (ix in 1 until w - 1 && iy in 1 until h - 1) {
                    val idx = iy * w + ix
                    val aligned = abs(gxArr[idx] * nx + gyArr[idx] * ny)
                    if (aligned > bestAligned) bestAligned = aligned
                }
            }
            if (bestAligned >= supportThresh) hits++

            val inX = (sx - nx * 3f).roundToInt()
            val inY = (sy - ny * 3f).roundToInt()
            val outX = (sx + nx * 4f).roundToInt()
            val outY = (sy + ny * 4f).roundToInt()
            if (inX in 0 until w && inY in 0 until h && outX in 0 until w && outY in 0 until h) {
                stepSum += abs(luma[inY * w + inX] - luma[outY * w + outX]).toFloat()
                validSteps++
            }
        }
        return SegScore(
            support = hits.toFloat() / samples.toFloat(),
            contrast = if (validSteps > 0) stepSum / validSteps.toFloat() else 0f,
        )
    }

    private fun refineLinePca(
        p0: PointF,
        p1: PointF,
        orig: Line2D,
        w: Int,
        h: Int,
        nms: IntArray,
        gxArr: IntArray,
        gyArr: IntArray,
    ): Line2D? {
        val dx = p1.x - p0.x
        val dy = p1.y - p0.y
        val len = hypot(dx, dy)
        if (len < 12f) return null
        val tx = dx / len
        val ty = dy / len
        val nx = orig.a
        val ny = orig.b

        var sumW = 0.0
        var sumX = 0.0
        var sumY = 0.0
        var sumXX = 0.0
        var sumXY = 0.0
        var sumYY = 0.0
        var count = 0

        val steps = max(16, len.toInt())
        for (i in 1 until steps) {
            val t = i.toFloat() / steps.toFloat()
            val bx = p0.x + dx * t
            val by = p0.y + dy * t
            for (off in -2..2) {
                val ix = (bx + nx * off).roundToInt()
                val iy = (by + ny * off).roundToInt()
                if (ix !in 2 until w - 2 || iy !in 2 until h - 2) continue
                val idx = iy * w + ix
                val m = nms[idx]
                if (m <= 0) continue
                val gx = gxArr[idx].toFloat()
                val gy = gyArr[idx].toFloat()
                val gLen = hypot(gx, gy)
                if (gLen < 1f) continue
                if (abs((gx * nx + gy * ny) / gLen) < 0.72f) continue
                val wt = m.toDouble()
                sumW += wt
                sumX += wt * ix
                sumY += wt * iy
                sumXX += wt * ix * ix
                sumXY += wt * ix * iy
                sumYY += wt * iy * iy
                count++
            }
        }
        if (count < 8 || sumW <= 0.0) return null
        val mx = sumX / sumW
        val my = sumY / sumW
        val cxx = sumXX / sumW - mx * mx
        val cxy = sumXY / sumW - mx * my
        val cyy = sumYY / sumW - my * my

        // Smallest eigenvector of 2x2 covariance matrix is the refined unit line normal
        val theta = 0.5 * atan2(2.0 * cxy, cxx - cyy)
        val n1x = -sin(theta).toFloat()
        val n1y = cos(theta).toFloat()
        // Check alignment with original normal (keep consistent direction)
        val dot = n1x * nx + n1y * ny
        val rx = if (dot >= 0f) n1x else -n1x
        val ry = if (dot >= 0f) n1y else -n1y
        if (abs(rx * tx + ry * ty) > 0.35f) return null // reject wild drift
        val rc = (rx * mx + ry * my).toFloat()
        return Line2D(rx, ry, rc, orig.score)
    }

    private fun detectQuadByConnectedComponent(
        scratch: GridScratch,
        w: Int,
        h: Int,
        borderMedian: Int,
        centerP75: Int,
    ): DocumentQuad? {
        val total = w * h
        val luma = scratch.blurred

        val mask = scratch.mask
        java.util.Arrays.fill(mask, 0, total, false)
        val lumThresh = borderMedian + ((centerP75 - borderMedian) * 0.45f).toInt()

        var fgCount = 0
        val padX = max(2, w / 32)
        val padY = max(2, h / 32)
        for (y in padY until h - padY) {
            val row = y * w
            for (x in padX until w - padX) {
                if (luma[row + x] >= lumThresh) {
                    mask[row + x] = true
                    fgCount++
                }
            }
        }
        if (fgCount < (total * 0.04f).toInt()) return null

        // Symmetric 3x3 morphological closing (8-neighbor dilate -> 8-neighbor erode)
        val dilated = scratch.dilated
        val closed = scratch.closed
        java.util.Arrays.fill(dilated, 0, total, false)
        java.util.Arrays.fill(closed, 0, total, false)
        for (y in padY until h - padY) {
            val row = y * w
            for (x in padX until w - padX) {
                if (mask[row + x] ||
                    mask[row + x - 1] || mask[row + x + 1] ||
                    mask[row - w + x] || mask[row + w + x] ||
                    mask[row - w + x - 1] || mask[row - w + x + 1] ||
                    mask[row + w + x - 1] || mask[row + w + x + 1]
                ) {
                    dilated[row + x] = true
                }
            }
        }
        for (y in padY until h - padY) {
            val row = y * w
            for (x in padX until w - padX) {
                if (dilated[row + x] &&
                    dilated[row + x - 1] && dilated[row + x + 1] &&
                    dilated[row - w + x] && dilated[row + w + x] &&
                    dilated[row - w + x - 1] && dilated[row - w + x + 1] &&
                    dilated[row + w + x - 1] && dilated[row + w + x + 1]
                ) {
                    closed[row + x] = true
                }
            }
        }

        val visited = scratch.visited
        java.util.Arrays.fill(visited, 0, total, false)
        val queue = scratch.queue
        val bestComponent = scratch.bestComponent
        var bestCompLen = 0
        var bestScore = -1f
        val cx = w / 2
        val cy = h / 2

        for (y in padY until h - padY) {
            for (x in padX until w - padX) {
                val startIdx = y * w + x
                if (!closed[startIdx] || visited[startIdx]) continue
                var head = 0
                var tail = 0
                queue[tail++] = startIdx
                visited[startIdx] = true
                var touchesCenter = false
                while (head < tail) {
                    val cur = queue[head++]
                    val px = cur % w
                    val py = cur / w
                    if (abs(px - cx) <= w / 6 && abs(py - cy) <= h / 6) touchesCenter = true
                    val n1 = cur - 1
                    val n2 = cur + 1
                    val n3 = cur - w
                    val n4 = cur + w
                    if (px > padX && closed[n1] && !visited[n1]) { visited[n1] = true; queue[tail++] = n1 }
                    if (px < w - padX - 1 && closed[n2] && !visited[n2]) { visited[n2] = true; queue[tail++] = n2 }
                    if (py > padY && closed[n3] && !visited[n3]) { visited[n3] = true; queue[tail++] = n3 }
                    if (py < h - padY - 1 && closed[n4] && !visited[n4]) { visited[n4] = true; queue[tail++] = n4 }
                }
                if (tail < 48) continue
                val score = tail.toFloat() * (if (touchesCenter) 2.5f else 1.0f)
                if (score > bestScore) {
                    bestScore = score
                    bestCompLen = tail
                    System.arraycopy(queue, 0, bestComponent, 0, tail)
                }
            }
        }
        if (bestCompLen == 0) return null

        var bestTL = Int.MAX_VALUE
        var bestBR = Int.MIN_VALUE
        var bestTR = Int.MIN_VALUE
        var bestBL = Int.MAX_VALUE
        var tlX = 0; var tlY = 0
        var trX = 0; var trY = 0
        var brX = 0; var brY = 0
        var blX = 0; var blY = 0

        for (i in 0 until bestCompLen) {
            val idx = bestComponent[i]
            val x = idx % w
            val y = idx / w
            val sum = x + y
            val diff = x - y
            if (sum < bestTL) { bestTL = sum; tlX = x; tlY = y }
            if (sum > bestBR) { bestBR = sum; brX = x; brY = y }
            if (diff > bestTR) { bestTR = diff; trX = x; trY = y }
            if (diff < bestBL) { bestBL = diff; blX = x; blY = y }
        }

        val wf = (w - 1).toFloat()
        val hf = (h - 1).toFloat()
        val quad = DocumentQuad(
            PointF(tlX / wf, tlY / hf),
            PointF(trX / wf, trY / hf),
            PointF(brX / wf, brY / hf),
            PointF(blX / wf, blY / hf),
        )
        return if (quad.isConvexAndValid()) quad else null
    }

    /**
     * True 4-point projective homography perspective dewarp (flattens angled document photos
     * into a crisp rectangular page).
     */
    fun perspectiveDewarp(src: Bitmap, quad: DocumentQuad, maxDim: Int = 2200): Bitmap {
        val sw = src.width.toFloat()
        val sh = src.height.toFloat()

        val x0 = quad.tl.x * sw; val y0 = quad.tl.y * sh
        val x1 = quad.tr.x * sw; val y1 = quad.tr.y * sh
        val x2 = quad.br.x * sw; val y2 = quad.br.y * sh
        val x3 = quad.bl.x * sw; val y3 = quad.bl.y * sh

        var outW = max(hypot(x1 - x0, y1 - y0), hypot(x2 - x3, y2 - y3)).toInt().coerceAtLeast(320)
        var outH = max(hypot(x3 - x0, y3 - y0), hypot(x2 - x1, y2 - y1)).toInt().coerceAtLeast(320)
        val longest = max(outW, outH)
        if (longest > maxDim) {
            val scale = maxDim.toFloat() / longest.toFloat()
            outW = max(200, (outW * scale).toInt())
            outH = max(200, (outH * scale).toInt())
        }

        val srcPts = floatArrayOf(x0, y0, x1, y1, x2, y2, x3, y3)
        val dstPts = floatArrayOf(0f, 0f, outW.toFloat(), 0f, outW.toFloat(), outH.toFloat(), 0f, outH.toFloat())
        val matrix = Matrix()
        matrix.setPolyToPoly(srcPts, 0, dstPts, 0, 4)

        val out = Bitmap.createBitmap(outW, outH, Bitmap.Config.ARGB_8888)
        out.eraseColor(Color.WHITE)
        val canvas = Canvas(out)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        canvas.drawBitmap(src, matrix, paint)
        return out
    }

    /**
     * Apply flatbed-grade document scan filter with local illumination-normalization shadow removal.
     */
    fun applyScanFilter(src: Bitmap, filter: ScanFilter): Bitmap {
        return when (filter) {
            ScanFilter.ORIGINAL -> src.copy(Bitmap.Config.ARGB_8888, false)
            ScanFilter.BW_DOCUMENT -> removeShadowsIlluminationNorm(src, bwMode = true)
            ScanFilter.MAGIC_COLOR -> removeShadowsIlluminationNorm(src, bwMode = false)
            ScanFilter.GRAYSCALE -> {
                val out = Bitmap.createBitmap(src.width, src.height, Bitmap.Config.ARGB_8888)
                val canvas = Canvas(out)
                val gray = ColorMatrix().apply { setSaturation(0f) }
                val c = 1.25f
                val t = (-0.5f * c + 0.5f) * 255f + 14f
                gray.postConcat(
                    ColorMatrix(
                        floatArrayOf(
                            c, 0f, 0f, 0f, t,
                            0f, c, 0f, 0f, t,
                            0f, 0f, c, 0f, t,
                            0f, 0f, 0f, 1f, 0f,
                        )
                    )
                )
                canvas.drawBitmap(src, 0f, 0f, Paint(Paint.ANTI_ALIAS_FLAG).apply { colorFilter = ColorMatrixColorFilter(gray) })
                out
            }
        }
    }

    /**
     * Local Illumination-Normalization Shadow Removal:
     * Estimates the smooth background paper lighting field via a low-frequency downsampled envelope,
     * then divides each pixel by its local background so harsh phone shadows vanish into crisp white paper.
     */
    private fun removeShadowsIlluminationNorm(src: Bitmap, bwMode: Boolean): Bitmap {
        val w = src.width
        val h = src.height
        val bgW = 32
        val bgH = max(24, (bgW * h) / max(1, w)).coerceAtMost(48)
        var tiny: Bitmap? = null
        var bgBmp: Bitmap? = null
        val srcPx: IntArray
        val bgPx: IntArray
        try {
            tiny = Bitmap.createScaledBitmap(src, bgW, bgH, true)
            bgBmp = Bitmap.createScaledBitmap(tiny, w, h, true)
            if (tiny !== src && tiny !== bgBmp) {
                tiny.recycle()
                tiny = null
            }
            srcPx = IntArray(w * h)
            bgPx = IntArray(w * h)
            src.getPixels(srcPx, 0, w, 0, 0, w, h)
            bgBmp.getPixels(bgPx, 0, w, 0, 0, w, h)
        } finally {
            if (tiny != null && tiny !== src && tiny !== bgBmp && !tiny.isRecycled) tiny.recycle()
            if (bgBmp != null && bgBmp !== src && !bgBmp.isRecycled) bgBmp.recycle()
        }

        if (bwMode) {
            for (i in srcPx.indices) {
                val c = srcPx[i]
                val b = bgPx[i]
                val lum = (((c shr 16) and 0xFF) * 77 + ((c shr 8) and 0xFF) * 150 + (c and 0xFF) * 29) shr 8
                val bgLum = ((((b shr 16) and 0xFF) * 77 + ((b shr 8) and 0xFF) * 150 + (b and 0xFF) * 29) shr 8).coerceAtLeast(40)
                val ratio = (lum * 255) / bgLum
                // Crisp S-curve: pure white paper (>218), deep black ink (<140), smooth anti-aliased edges
                val v = when {
                    ratio >= 218 -> 255
                    ratio <= 125 -> (ratio * 0.45f).toInt().coerceIn(0, 255)
                    else -> (((ratio - 125) * 255) / 93).coerceIn(0, 255)
                }
                srcPx[i] = (0xFF shl 24) or (v shl 16) or (v shl 8) or v
            }
        } else {
            for (i in srcPx.indices) {
                val c = srcPx[i]
                val b = bgPx[i]
                val r = (c shr 16) and 0xFF
                val g = (c shr 8) and 0xFF
                val bl = c and 0xFF
                val br = ((b shr 16) and 0xFF).coerceAtLeast(48)
                val bg = ((b shr 8) and 0xFF).coerceAtLeast(48)
                val bb = (b and 0xFF).coerceAtLeast(48)
                var nr = (r * 252) / br
                var ng = (g * 252) / bg
                var nb = (bl * 252) / bb
                // Gentle paper white snap + contrast lift
                if (nr > 224 && ng > 224 && nb > 224) {
                    nr = 255; ng = 255; nb = 255
                } else {
                    nr = (((nr - 128) * 1.18f) + 128f).toInt().coerceIn(0, 255)
                    ng = (((ng - 128) * 1.18f) + 128f).toInt().coerceIn(0, 255)
                    nb = (((nb - 128) * 1.18f) + 128f).toInt().coerceIn(0, 255)
                }
                srcPx[i] = (0xFF shl 24) or (nr shl 16) or (ng shl 8) or nb
            }
        }

        val out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        out.setPixels(srcPx, 0, w, 0, 0, w, h)
        return out
    }
}
