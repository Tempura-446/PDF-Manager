// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.pdf.PdfDocument
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.pdf.PrintedPdfDocument
import java.io.FileOutputStream
import java.util.concurrent.Executors
import kotlin.math.min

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

/**
 * Native Android [PrintDocumentAdapter] supporting direct streaming of unlocked PDFs
 * and high-DPI rendered output for partial ranges, CBZ comics, images, EPUBs, and text/Markdown.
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
                val pdfDoc = PrintedPdfDocument(context, printAttrs)
                try {
                    for ((outIdx, pageIdx) in selectedIndices.withIndex()) {
                        if (cancellationSignal?.isCanceled == true) {
                            callback.onWriteCancelled()
                            return@execute
                        }
                        val bmp = synchronized(docLock) {
                            doc.renderPage(pageIdx, 1650, cropMargins = false, rotationDeg = 0)
                        }
                        try {
                            val pageInfo = PdfDocument.PageInfo.Builder(
                                printAttrs.mediaSize?.widthMils?.let { (it * 72f / 1000f).toInt() }?.coerceAtLeast(300) ?: 612,
                                printAttrs.mediaSize?.heightMils?.let { (it * 72f / 1000f).toInt() }?.coerceAtLeast(300) ?: 792,
                                outIdx,
                            ).create()
                            val pdfPage = pdfDoc.startPage(pageInfo)
                            val canvas = pdfPage.canvas
                            canvas.drawColor(Color.WHITE)
                            if (bmp != null && !bmp.isRecycled && bmp.width > 0 && bmp.height > 0) {
                                val scale = min(
                                    canvas.width.toFloat() / bmp.width.toFloat(),
                                    canvas.height.toFloat() / bmp.height.toFloat(),
                                )
                                val dx = (canvas.width - bmp.width * scale) / 2f
                                val dy = (canvas.height - bmp.height * scale) / 2f
                                val m = Matrix().apply {
                                    postScale(scale, scale)
                                    postTranslate(dx, dy)
                                }
                                canvas.drawBitmap(bmp, m, null)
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
