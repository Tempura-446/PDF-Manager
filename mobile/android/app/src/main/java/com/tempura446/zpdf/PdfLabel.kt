// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.graphics.image.LosslessFactory
import com.tom_roush.pdfbox.util.Matrix
import java.text.Normalizer
import kotlin.math.ceil

/**
 * One line of bold text for a page of [doc], in any script. The PDF's own
 * Helvetica has the letters of Western Europe, and is written as text. Anything
 * else (Łódź, Привет, 山田, عربي) is drawn by the phone, which has the fonts and
 * knows how the letters join, and put on the page as a sharp, see-through picture.
 */
internal class PdfLabel(private val doc: PDDocument, private val text: String) {
    private val font = PDType1Font.HELVETICA_BOLD
    private val written: Float? = try { font.getStringWidth(text) / 1000f } catch (_: IllegalArgumentException) { null }
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
        textSize = 100f
    }

    /** The width of the text at 1 point high. */
    val width: Float = (written ?: (paint.measureText(text) / 100f)).coerceAtLeast(0.5f)

    /** Draw it [size] points high, starting at [at] on the baseline. */
    fun draw(cs: PDPageContentStream, at: Matrix, size: Float, color: Int) {
        cs.saveGraphicsState()
        if (written != null) {
            cs.setNonStrokingColor(Color.red(color), Color.green(color), Color.blue(color))
            cs.beginText()
            cs.setFont(font, size)
            cs.setTextMatrix(at)
            cs.showText(text)
            cs.endText()
        } else {
            val dots = (size * DOTS_PER_POINT).coerceAtMost(MAX_WIDTH / width)  // (how high the letters are drawn)
            paint.textSize = dots
            paint.color = color or (0xFF shl 24)
            val line = paint.fontMetrics
            val high = ceil(line.bottom - line.top).toInt().coerceAtLeast(1)
            val wide = ceil(paint.measureText(text)).toInt().coerceAtLeast(1)
            val bmp = Bitmap.createBitmap(wide, high, Bitmap.Config.ARGB_8888)
            val image = try {
                Canvas(bmp).drawText(text, 0f, -line.top, paint)
                LosslessFactory.createFromImage(doc, bmp)
            } finally {
                bmp.recycle()
            }
            val points = size / dots
            at.concatenate(Matrix(wide * points, 0f, 0f, high * points, 0f, -line.bottom * points))
            cs.drawImage(image, at)
        }
        cs.restoreGraphicsState()
    }

    companion object {
        private const val DOTS_PER_POINT = 6f
        private const val MAX_WIDTH = 3000f

        /** What was typed, as one line: letters and their accents joined, no control characters. */
        fun typed(text: String): String =
            Normalizer.normalize(text, Normalizer.Form.NFC).replace(Regex("[\\p{Cc}\\s]+"), " ").trim()
    }
}
