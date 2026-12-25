// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Rect
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.common.PDRectangle
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.graphics.image.JPEGFactory
import com.tom_roush.pdfbox.pdmodel.graphics.state.RenderingMode
import java.io.File
import java.io.FileOutputStream
import kotlin.math.max

data class OcrLineBox(
    val text: String,
    val leftNorm: Float,
    val topNorm: Float,
    val rightNorm: Float,
    val bottomNorm: Float,
)

data class OcrPageResult(
    val fullText: String,
    val lines: List<OcrLineBox>,
)

/**
 * 100% On-Device Offline OCR Engine powered by Google ML Kit Text Recognition (bundled Latin model).
 * Zero cloud uploads, works in Airplane Mode:
 *  - Instant page text extraction for copying text from scanned/image PDFs
 *  - Full Searchable PDF generation (embeds invisible selectable text layer at exact coordinates)
 */
object OfflineOcrEngine {

    /**
     * Synchronously run on-device ML Kit OCR on a rendered page [bitmap].
     * Call from a background thread.
     */
    fun recognizeBitmap(bitmap: Bitmap): OcrPageResult {
        val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        try {
            val image = InputImage.fromBitmap(bitmap, 0)
            val result = Tasks.await(recognizer.process(image))
            val w = max(1, bitmap.width).toFloat()
            val h = max(1, bitmap.height).toFloat()
            val lines = ArrayList<OcrLineBox>()
            for (block in result.textBlocks) {
                for (line in block.lines) {
                    val txt = line.text.trim()
                    val box: Rect = line.boundingBox ?: continue
                    if (txt.isEmpty()) continue
                    lines.add(
                        OcrLineBox(
                            text = txt,
                            leftNorm = (box.left / w).coerceIn(0f, 1f),
                            topNorm = (box.top / h).coerceIn(0f, 1f),
                            rightNorm = (box.right / w).coerceIn(0f, 1f),
                            bottomNorm = (box.bottom / h).coerceIn(0f, 1f),
                        )
                    )
                }
            }
            return OcrPageResult(result.text.trim(), lines)
        } finally {
            try { recognizer.close() } catch (_: Exception) {}
        }
    }

    /**
     * Convert any scanned or image-only PDF into a 100% searchable, selectable PDF offline.
     * Renders each page, runs on-device OCR, and writes an invisible PDF text layer
     * (`RenderingMode.NEITHER`) aligned with the page image.
     * Returns `(pageCount, totalLinesRecognized)`.
     */
    fun ocrPdfToSearchablePdf(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        onProgress: ((Int, Int) -> Unit)? = null,
    ): Pair<Int, Int> {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = File(context.cacheDir, "ocr_in_${System.nanoTime()}.pdf")
        val tmpOut = File(context.cacheDir, "ocr_out_${System.nanoTime()}.pdf")
        try {
            context.contentResolver.openInputStream(srcUri)?.use { input ->
                FileOutputStream(tmpIn).use { out -> input.copyTo(out, 65536) }
            } ?: throw IllegalStateException(context.getString(R.string.cant_read))

            var pfd: ParcelFileDescriptor? = null
            var renderer: PdfRenderer? = null
            var totalLines = 0
            var pageCount = 0
            try {
                pfd = ParcelFileDescriptor.open(tmpIn, ParcelFileDescriptor.MODE_READ_ONLY)
                renderer = PdfRenderer(pfd)
                pageCount = renderer.pageCount
                PDDocument().use { outDoc ->
                    for (i in 0 until pageCount) {
                        onProgress?.invoke(i + 1, pageCount)
                        val page = renderer.openPage(i)
                        val ptW: Float
                        val ptH: Float
                        val bmp = try {
                            ptW = page.width.toFloat().coerceAtLeast(72f)
                            ptH = page.height.toFloat().coerceAtLeast(72f)
                            // Render at crisp ~180 DPI (genuinely capped at 1800px max edge for large blueprints)
                            val scale = (1800f / max(ptW, ptH)).coerceIn(0.1f, 2.5f)
                            val bmpW = (ptW * scale).toInt().coerceAtLeast(100)
                            val bmpH = (ptH * scale).toInt().coerceAtLeast(100)
                            Bitmap.createBitmap(bmpW, bmpH, Bitmap.Config.ARGB_8888).also { target ->
                                Canvas(target).drawColor(Color.WHITE)
                                page.render(target, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                            }
                        } finally {
                            page.close()
                        }
                        val ocr: OcrPageResult
                        val imgObj = try {

                            ocr = try {
                                recognizeBitmap(bmp)
                            } catch (_: Exception) {
                                OcrPageResult("", emptyList())
                            }
                            totalLines += ocr.lines.size
                            JPEGFactory.createFromImage(outDoc, bmp, 0.88f)
                        } finally {
                            if (!bmp.isRecycled) bmp.recycle()
                        }

                        val pdPage = PDPage(PDRectangle(ptW, ptH))
                        outDoc.addPage(pdPage)

                        PDPageContentStream(outDoc, pdPage).use { cs ->
                            cs.drawImage(imgObj, 0f, 0f, ptW, ptH)
                            if (ocr.lines.isNotEmpty()) {
                                cs.setRenderingMode(RenderingMode.NEITHER)
                                val font = PDType1Font.HELVETICA
                                for (line in ocr.lines) {
                                    val clean = sanitizeWinAnsi(line.text)
                                    if (clean.isEmpty()) continue
                                    val boxW = ((line.rightNorm - line.leftNorm) * ptW).coerceAtLeast(6f)
                                    val boxH = ((line.bottomNorm - line.topNorm) * ptH).coerceAtLeast(6f)
                                    val fontSize = (boxH * 0.82f).coerceIn(5f, 48f)
                                    val pdfX = line.leftNorm * ptW
                                    val pdfY = (1f - line.bottomNorm) * ptH + boxH * 0.12f
                                    try {
                                        val rawWidth = (font.getStringWidth(clean) / 1000f) * fontSize
                                        val horizScale = if (rawWidth > 1f) ((boxW / rawWidth) * 100f).coerceIn(40f, 250f) else 100f
                                        cs.beginText()
                                        cs.setFont(font, fontSize)
                                        cs.setHorizontalScaling(horizScale)
                                        cs.newLineAtOffset(pdfX, pdfY.coerceIn(2f, ptH - 4f))
                                        cs.showText(clean)
                                        cs.endText()
                                    } catch (_: Exception) {
                                        // Skip unencodable glyph sequence cleanly
                                    }
                                }
                                cs.setHorizontalScaling(100f)
                                cs.setRenderingMode(RenderingMode.FILL)
                            }
                        }
                    }
                    outDoc.save(tmpOut)
                }
            } finally {
                try { renderer?.close() } catch (_: Exception) {}
                try { pfd?.close() } catch (_: Exception) {}
            }

            context.contentResolver.openOutputStream(destUri, "wt")?.use { out ->
                tmpOut.inputStream().use { input -> input.copyTo(out, 65536) }
            } ?: throw IllegalStateException(context.getString(R.string.cant_write))
            return Pair(pageCount, totalLines)
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    private fun sanitizeWinAnsi(input: String): String {
        val sb = StringBuilder(input.length)
        for (ch in input) {
            val code = ch.code
            if (code in 32..126 || code in 160..255) {
                sb.append(ch)
            } else {
                sb.append(' ')
            }
        }
        return sb.toString().trim()
    }
}
