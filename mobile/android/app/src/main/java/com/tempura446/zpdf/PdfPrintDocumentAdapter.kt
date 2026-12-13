// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.pdf.PdfDocument
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.pdf.PrintedPdfDocument
import java.io.ByteArrayOutputStream
import java.io.FileOutputStream
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

internal fun isAllPagesSelected(pages: Array<PageRange>?, totalPages: Int): Boolean {
    if (pages == null || pages.isEmpty()) return true
    for (r in pages) {
        if (r == PageRange.ALL_PAGES) return true
        if (r.start <= 0 && r.end >= (totalPages - 1).coerceAtLeast(0)) return true
    }
    return false
}

internal fun expandPageRanges(pages: Array<PageRange>?, totalPages: Int): List<Int> {
    if (totalPages <= 0) return emptyList()
    if (pages == null || pages.isEmpty()) return (0 until totalPages).toList()
    val out = LinkedHashSet<Int>()
    for (r in pages) {
        if (r == PageRange.ALL_PAGES) return (0 until totalPages).toList()
        val lo = r.start.coerceIn(0, totalPages - 1)
        val hi = r.end.coerceIn(lo, totalPages - 1)
        for (i in lo..hi) out.add(i)
    }
    return out.toList()
}

internal fun computePrintTargetDpi(horizontalDpi: Int?, verticalDpi: Int?): Int =
    max(horizontalDpi ?: 0, verticalDpi ?: 0).let { if (it <= 0) 300 else it }.coerceIn(300, 600)

internal fun computePrintRenderWidthPx(
    mediaWidthMils: Int?,
    dpi: Int,
    leftMarginMils: Int = 0,
    rightMarginMils: Int = 0,
): Int {
    val safeWidthMils = (mediaWidthMils ?: 8500).coerceAtLeast(3000)
    val maxMarginMils = safeWidthMils * 0.25f
    val leftMils = leftMarginMils.coerceAtLeast(0).toFloat().coerceAtMost(maxMarginMils)
    val rightMils = rightMarginMils.coerceAtLeast(0).toFloat().coerceAtMost(maxMarginMils)
    val printableIn = ((safeWidthMils - leftMils - rightMils) / 1000f).coerceAtLeast(1f)
    return (printableIn * dpi.coerceIn(300, 600)).roundToInt().coerceIn(2400, 5100)
}

internal data class PrintFitLayout(
    val pageWidthPt: Int,
    val pageHeightPt: Int,
    val contentLeftPt: Float,
    val contentTopPt: Float,
    val contentWidthPt: Float,
    val contentHeightPt: Float,
    val scale: Float,
    val translateX: Float,
    val translateY: Float,
)

internal fun computeFitToPageLayout(
    pageWidthPt: Int,
    pageHeightPt: Int,
    leftMarginPt: Float,
    topMarginPt: Float,
    rightMarginPt: Float,
    bottomMarginPt: Float,
    bmpWidth: Int,
    bmpHeight: Int,
): PrintFitLayout {
    val safePageW = pageWidthPt.coerceAtLeast(300)
    val safePageH = pageHeightPt.coerceAtLeast(300)
    val left = leftMarginPt.coerceAtLeast(0f).coerceAtMost(safePageW * 0.25f)
    val right = rightMarginPt.coerceAtLeast(0f).coerceAtMost(safePageW * 0.25f)
    val top = topMarginPt.coerceAtLeast(0f).coerceAtMost(safePageH * 0.25f)
    val bottom = bottomMarginPt.coerceAtLeast(0f).coerceAtMost(safePageH * 0.25f)
    val contentW = (safePageW - left - right).coerceAtLeast(1f)
    val contentH = (safePageH - top - bottom).coerceAtLeast(1f)
    val scale = if (bmpWidth > 0 && bmpHeight > 0) {
        min(contentW / bmpWidth.toFloat(), contentH / bmpHeight.toFloat())
    } else {
        1f
    }
    val tx = left + (contentW - bmpWidth * scale) / 2f
    val ty = top + (contentH - bmpHeight * scale) / 2f
    return PrintFitLayout(
        pageWidthPt = safePageW,
        pageHeightPt = safePageH,
        contentLeftPt = left,
        contentTopPt = top,
        contentWidthPt = contentW,
        contentHeightPt = contentH,
        scale = scale,
        translateX = tx,
        translateY = ty,
    )
}

/**
 * Native Android [PrintDocumentAdapter] supporting direct streaming of unlocked PDFs,
 * lossless PDF page subsetting for partial ranges, and high-DPI (300–600 DPI)
 * fit-to-page rendered output for CBZ comics, images, EPUBs, and text/Markdown.
 */
class PdfPrintDocumentAdapter(
    private val context: Context,
    private val doc: OfflineDocument,
    private val docLock: Any,
    private val jobTitle: String,
) : PrintDocumentAdapter() {
    private val printExecutor = Executors.newSingleThreadExecutor()
    private var printAttrs: PrintAttributes = PrintAttributes.Builder()
        .setMediaSize(PrintAttributes.MediaSize.NA_LETTER)
        .setResolution(PrintAttributes.Resolution("zpdf", "ZPDF", 300, 300))
        .setMinMargins(PrintAttributes.Margins.NO_MARGINS)
        .build()

    override fun onLayout(
        oldAttributes: PrintAttributes?,
        newAttributes: PrintAttributes,
        cancellationSignal: CancellationSignal?,
        callback: LayoutResultCallback,
        extras: Bundle?,
    ) {
        if (cancellationSignal?.isCanceled == true) {
            callback.onLayoutCancelled()
            return
        }
        printAttrs = newAttributes
        val safeName = jobTitle.ifBlank { doc.title }.ifBlank { "ZPDF_Document.pdf" }
        val info = PrintDocumentInfo.Builder(safeName)
            .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT)
            .setPageCount(doc.pageCount.coerceAtLeast(1))
            .build()
        callback.onLayoutFinished(info, true)
    }

    override fun onWrite(
        pages: Array<PageRange>,
        destination: ParcelFileDescriptor,
        cancellationSignal: CancellationSignal?,
        callback: WriteResultCallback,
    ) {
        printExecutor.execute {
            if (cancellationSignal?.isCanceled == true) {
                try { destination.close() } catch (_: Exception) {}
                callback.onWriteCancelled()
                return@execute
            }
            try {
                val total = doc.pageCount.coerceAtLeast(1)
                if (doc is PdfOfflineDocument && isAllPagesSelected(pages, total)) {
                    var ok = false
                    FileOutputStream(destination.fileDescriptor).use { out ->
                        if (cancellationSignal?.isCanceled != true) {
                            ok = doc.copyPrintablePdfTo(out)
                        }
                    }
                    if (cancellationSignal?.isCanceled == true) {
                        callback.onWriteCancelled()
                        return@execute
                    }
                    if (ok) {
                        callback.onWriteFinished(arrayOf(PageRange.ALL_PAGES))
                        return@execute
                    }
                }

                val selectedIndices = expandPageRanges(pages, total)
                if (selectedIndices.isEmpty()) {
                    callback.onWriteCancelled()
                    return@execute
                }

                if (doc is PdfOfflineDocument) {
                    val baos = ByteArrayOutputStream()
                    val subsetOk = if (cancellationSignal?.isCanceled != true) {
                        doc.copyPrintablePdfPagesTo(selectedIndices, baos)
                    } else {
                        false
                    }
                    if (cancellationSignal?.isCanceled == true) {
                        callback.onWriteCancelled()
                        return@execute
                    }
                    if (subsetOk && baos.size() > 0) {
                        FileOutputStream(destination.fileDescriptor).use { out ->
                            baos.writeTo(out)
                            out.flush()
                        }
                        callback.onWriteFinished(pages)
                        return@execute
                    }
                }

                val targetDpi = computePrintTargetDpi(
                    printAttrs.resolution?.horizontalDpi,
                    printAttrs.resolution?.verticalDpi,
                )
                val minMargins = printAttrs.minMargins
                val targetWidthPx = computePrintRenderWidthPx(
                    printAttrs.mediaSize?.widthMils,
                    targetDpi,
                    minMargins?.leftMils ?: 0,
                    minMargins?.rightMils ?: 0,
                )
                val pageW = printAttrs.mediaSize?.widthMils?.let { (it * 72f / 1000f).roundToInt() }?.coerceAtLeast(300) ?: 612
                val pageH = printAttrs.mediaSize?.heightMils?.let { (it * 72f / 1000f).roundToInt() }?.coerceAtLeast(300) ?: 792
                val leftPt = (minMargins?.leftMils ?: 0) * 72f / 1000f
                val topPt = (minMargins?.topMils ?: 0) * 72f / 1000f
                val rightPt = (minMargins?.rightMils ?: 0) * 72f / 1000f
                val bottomPt = (minMargins?.bottomMils ?: 0) * 72f / 1000f
                val bitmapPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)

                val pdfDoc = PrintedPdfDocument(context, printAttrs)
                try {
                    for ((outIdx, pageIdx) in selectedIndices.withIndex()) {
                        if (cancellationSignal?.isCanceled == true) {
                            callback.onWriteCancelled()
                            return@execute
                        }
                        val bmp = synchronized(docLock) {
                            doc.renderPageForPrint(pageIdx, targetWidthPx, rotationDeg = 0)
                        }
                        try {
                            val layout = computeFitToPageLayout(
                                pageWidthPt = pageW,
                                pageHeightPt = pageH,
                                leftMarginPt = leftPt,
                                topMarginPt = topPt,
                                rightMarginPt = rightPt,
                                bottomMarginPt = bottomPt,
                                bmpWidth = bmp?.width ?: 0,
                                bmpHeight = bmp?.height ?: 0,
                            )
                            val pageInfo = PdfDocument.PageInfo.Builder(
                                layout.pageWidthPt,
                                layout.pageHeightPt,
                                outIdx,
                            ).create()
                            val pdfPage = pdfDoc.startPage(pageInfo)
                            val canvas = pdfPage.canvas
                            canvas.drawColor(Color.WHITE)
                            if (bmp != null && !bmp.isRecycled && bmp.width > 0 && bmp.height > 0) {
                                val m = Matrix().apply {
                                    postScale(layout.scale, layout.scale)
                                    postTranslate(layout.translateX, layout.translateY)
                                }
                                canvas.drawBitmap(bmp, m, bitmapPaint)
                            }
                            pdfDoc.finishPage(pdfPage)
                        } finally {
                            if (bmp != null && !bmp.isRecycled) bmp.recycle()
                        }
                    }
                    if (cancellationSignal?.isCanceled == true) {
                        callback.onWriteCancelled()
                        return@execute
                    }
                    FileOutputStream(destination.fileDescriptor).use { out ->
                        pdfDoc.writeTo(out)
                        out.flush()
                    }
                    callback.onWriteFinished(pages)
                } finally {
                    try { pdfDoc.close() } catch (_: Exception) {}
                }
            } catch (e: Exception) {
                if (cancellationSignal?.isCanceled == true) {
                    callback.onWriteCancelled()
                } else {
                    callback.onWriteFailed(e.message ?: "Print failed")
                }
            } finally {
                try { destination.close() } catch (_: Exception) {}
            }
        }
    }

    override fun onFinish() {
        super.onFinish()
        printExecutor.shutdownNow()
    }
}
