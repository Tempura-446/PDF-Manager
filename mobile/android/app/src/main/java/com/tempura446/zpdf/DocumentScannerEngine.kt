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
import java.nio.ByteBuffer
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

enum class ScanFilter(val label: String) {
    MAGIC_COLOR("Magic Color"),
    BW_DOCUMENT("B&W Scan"),
    GRAYSCALE("Grayscale"),
    ORIGINAL("Original"),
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
        if (area < 0.12f || area > 0.94f) return false
        if (!isPolygonConvex(tl, tr, br, bl)) return false
        val topW = hypot(tr.x - tl.x, tr.y - tl.y)
        val botW = hypot(br.x - bl.x, br.y - bl.y)
        val leftH = hypot(bl.x - tl.x, bl.y - tl.y)
        val rightH = hypot(br.x - tr.x, br.y - tr.y)
        return min(min(topW, botW), min(leftH, rightH)) >= 0.22f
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
 * - Zero-allocation real-time document boundary / 4-corner quad detection (~1-2ms on live CameraX Y-plane frames)
 * - 3x3 Gaussian pre-blur + morphological closing for reliable detection on light desks & partial shadows
 * - True 4-point projective homography perspective dewarp (Matrix.setPolyToPoly)
 * - Flatbed-grade Magic Color, Adaptive B&W Scan, Grayscale, and Original filters
 */
object DocumentScannerEngine {

    private const val MAX_GRID_CELLS = 96 * 144

    private class GridScratch {
        val luma = IntArray(MAX_GRID_CELLS)
        val blurred = IntArray(MAX_GRID_CELLS)
        val grad = IntArray(MAX_GRID_CELLS)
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
     * Y-plane [ByteBuffer] (~1-2ms, zero per-frame byte-array copies or GC churn).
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

        val gw = 96
        val gh = max(64, (gw * uprightH) / max(1, uprightW)).coerceAtMost(144)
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
        val gw = 96
        val gh = max(64, (gw * bmp.height) / max(1, bmp.width)).coerceAtMost(144)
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

    private fun detectQuadFromGrid(scratch: GridScratch, w: Int, h: Int): DocumentQuad? {
        val total = w * h
        val raw = scratch.luma
        val luma = scratch.blurred

        // 0. Fast 3x3 integer Gaussian pre-blur [1 2 1; 2 4 2; 1 2 1] >> 4 to suppress sensor noise & text texture
        System.arraycopy(raw, 0, luma, 0, w)
        System.arraycopy(raw, (h - 1) * w, luma, (h - 1) * w, w)
        for (y in 1 until h - 1) {
            val row = y * w
            luma[row] = raw[row]
            luma[row + w - 1] = raw[row + w - 1]
            for (x in 1 until w - 1) {
                val sum = raw[row - w + x - 1] + (raw[row - w + x] shl 1) + raw[row - w + x + 1] +
                    (raw[row + x - 1] shl 1) + (raw[row + x] shl 2) + (raw[row + x + 1] shl 1) +
                    raw[row + w + x - 1] + (raw[row + w + x] shl 1) + raw[row + w + x + 1]
                luma[row + x] = sum shr 4
            }
        }

        // 1. Estimate border background luminance vs center document luminance
        var borderSum = 0L
        var borderCnt = 0
        for (x in 0 until w) {
            borderSum += luma[x] + luma[(h - 1) * w + x]
            borderCnt += 2
        }
        for (y in 1 until h - 1) {
            borderSum += luma[y * w] + luma[y * w + (w - 1)]
            borderCnt += 2
        }
        val borderMean = (borderSum / max(1, borderCnt)).toInt()

        var centerSum = 0L
        var centerCnt = 0
        for (y in h / 4 until (h * 3) / 4) {
            val row = y * w
            for (x in w / 4 until (w * 3) / 4) {
                centerSum += luma[row + x]
                centerCnt++
            }
        }
        val centerMean = (centerSum / max(1, centerCnt)).toInt()

        // 2. Build foreground document mask (handles bright paper on darker/warm desk OR low-contrast Sobel edges)
        val mask = scratch.mask
        java.util.Arrays.fill(mask, 0, total, false)
        val brightPaper = (centerMean - borderMean) >= 14
        val lumThresh = if (brightPaper) {
            borderMean + ((centerMean - borderMean) * 0.45f).toInt()
        } else {
            -1
        }

        val grad = scratch.grad
        java.util.Arrays.fill(grad, 0, total, 0)
        var maxGrad = 1
        for (y in 1 until h - 1) {
            val row = y * w
            for (x in 1 until w - 1) {
                val gx = -luma[row - w + x - 1] + luma[row - w + x + 1] -
                    2 * luma[row + x - 1] + 2 * luma[row + x + 1] -
                    luma[row + w + x - 1] + luma[row + w + x + 1]
                val gy = -luma[row - w + x - 1] - 2 * luma[row - w + x] - luma[row - w + x + 1] +
                    luma[row + w + x - 1] + 2 * luma[row + w + x] + luma[row + w + x + 1]
                val mag = abs(gx) + abs(gy)
                grad[row + x] = mag
                if (mag > maxGrad) maxGrad = mag
            }
        }
        val edgeThresh = max(56, (maxGrad * 0.22f).toInt())

        var fgCount = 0
        val padX = max(2, w / 32)
        val padY = max(2, h / 32)
        for (y in padY until h - padY) {
            val row = y * w
            for (x in padX until w - padX) {
                val isFg = if (brightPaper) {
                    luma[row + x] >= lumThresh
                } else {
                    grad[row + x] >= edgeThresh
                }
                if (isFg) {
                    mask[row + x] = true
                    fgCount++
                }
            }
        }
        if (fgCount < (total * 0.035f).toInt()) return null

        // 2b. Fast 1-pass 3x3 morphological closing (dilate -> erode) to bridge shadow gaps & broken edges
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
                    dilated[row - w + x] && dilated[row + w + x]
                ) {
                    closed[row + x] = true
                }
            }
        }

        // 3. Isolate the largest connected foreground component (preferring center-overlapping paper)
        // so bright desk glare, coffee mugs, or table edges never pull the 4 corners off the document.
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
                if (tail < 36) continue
                val score = tail.toFloat() * (if (touchesCenter) 2.5f else 1.0f)
                if (score > bestScore) {
                    bestScore = score
                    bestCompLen = tail
                    System.arraycopy(queue, 0, bestComponent, 0, tail)
                }
            }
        }
        if (bestCompLen == 0) return null

        // 4. Extract the 4 extreme corners strictly from the winning connected document blob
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
        val tiny = Bitmap.createScaledBitmap(src, bgW, bgH, true)
        val bgBmp = Bitmap.createScaledBitmap(tiny, w, h, true)
        if (tiny !== src) tiny.recycle()

        val srcPx = IntArray(w * h)
        val bgPx = IntArray(w * h)
        src.getPixels(srcPx, 0, w, 0, 0, w, h)
        bgBmp.getPixels(bgPx, 0, w, 0, 0, w, h)
        bgBmp.recycle()

        val outPx = IntArray(w * h)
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
                outPx[i] = (0xFF shl 24) or (v shl 16) or (v shl 8) or v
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
                outPx[i] = (0xFF shl 24) or (nr shl 16) or (ng shl 8) or nb
            }
        }

        val out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        out.setPixels(outPx, 0, w, 0, 0, w, h)
        return out
    }
}
