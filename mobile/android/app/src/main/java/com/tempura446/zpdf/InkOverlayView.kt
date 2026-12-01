// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View

/**
 * Interactive translucent freehand drawing, highlighter & Fill-and-Sign Text Stamp overlay
 * anchored to the displayed PDF page's exact screen bounds [pageRectProvider].
 */
class InkOverlayView(context: Context) : View(context) {

    var activeColor: Int = Color.parseColor("#EF4444")
    var activeHighlighter: Boolean = false
    var textStampMode: Boolean = false
    var pendingSignature: SavedSignature? = null
    var activeWidthNorm: Float = 0.0055f

    var pageRectProvider: (() -> RectF?)? = null
    var onStrokesChanged: (() -> Unit)? = null
    var onRequestTextStamp: ((Float, Float) -> Unit)? = null
    var onSignatureStamped: (() -> Unit)? = null

    private val strokesByPage = LinkedHashMap<Int, MutableList<InkStroke>>()
    private val stampsByPage = LinkedHashMap<Int, MutableList<TextStamp>>()
    private val undoStack = ArrayList<Pair<Int, Boolean>>() // (pageIdx, isStamp)
    private var currentPage: Int = 0

    private var activePoints: MutableList<Pair<Float, Float>>? = null
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    }
    private val path = Path()

    fun setCurrentPage(pageIdx: Int) {
        currentPage = pageIdx
        activePoints = null
        invalidate()
    }

    fun addTextStamp(xNorm: Float, yNorm: Float, text: String) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val stamp = TextStamp(xNorm, yNorm, clean, activeColor)
        stampsByPage.getOrPut(currentPage) { mutableListOf() }.add(stamp)
        undoStack.add(currentPage to true)
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun stampSavedSignature(cxNorm: Float, cyNorm: Float, sig: SavedSignature, widthNorm: Float = 0.28f, heightNorm: Float = 0.085f) {
        val left = (cxNorm - widthNorm / 2f).coerceIn(0.02f, 1f - widthNorm)
        val top = (cyNorm - heightNorm / 2f).coerceIn(0.02f, 1f - heightNorm)
        val list = strokesByPage.getOrPut(currentPage) { mutableListOf() }
        for (rawStroke in sig.strokes) {
            if (rawStroke.size < 2) continue
            val mapped = rawStroke.map { (sx, sy) ->
                (left + sx * widthNorm).coerceIn(0f, 1f) to (top + sy * heightNorm).coerceIn(0f, 1f)
            }
            list.add(
                InkStroke(
                    points = mapped,
                    colorInt = activeColor,
                    widthNorm = 0.0048f,
                    isHighlighter = false,
                )
            )
            undoStack.add(currentPage to false)
        }
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun getAllStrokes(): Map<Int, List<InkStroke>> =
        strokesByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun getAllTextStamps(): Map<Int, List<TextStamp>> =
        stampsByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun hasAnyStrokes(): Boolean =
        strokesByPage.values.any { it.isNotEmpty() } || stampsByPage.values.any { it.isNotEmpty() }

    fun undoLastStroke(): Boolean {
        val idx = undoStack.indexOfLast { it.first == currentPage }
        if (idx >= 0) {
            val (_, isStamp) = undoStack.removeAt(idx)
            if (isStamp) {
                val list = stampsByPage[currentPage]
                if (!list.isNullOrEmpty()) list.removeAt(list.size - 1)
            } else {
                val list = strokesByPage[currentPage]
                if (!list.isNullOrEmpty()) list.removeAt(list.size - 1)
            }
            invalidate()
            onStrokesChanged?.invoke()
            return true
        }
        return false
    }

    fun clearCurrentPage() {
        strokesByPage[currentPage]?.clear()
        stampsByPage[currentPage]?.clear()
        undoStack.removeAll { it.first == currentPage }
        activePoints = null
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun clearAll() {
        strokesByPage.clear()
        stampsByPage.clear()
        undoStack.clear()
        activePoints = null
        invalidate()
        onStrokesChanged?.invoke()
    }

    private fun resolveBounds(): RectF {
        val provided = pageRectProvider?.invoke()
        if (provided != null && provided.width() > 10f && provided.height() > 10f) {
            return provided
        }
        return RectF(0f, 0f, width.toFloat().coerceAtLeast(1f), height.toFloat().coerceAtLeast(1f))
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (visibility != VISIBLE) return false
        val rect = resolveBounds()
        val nx = ((event.x - rect.left) / rect.width()).coerceIn(0f, 1f)
        val ny = ((event.y - rect.top) / rect.height()).coerceIn(0f, 1f)

        val sig = pendingSignature
        if (sig != null) {
            if (event.actionMasked == MotionEvent.ACTION_UP) {
                stampSavedSignature(nx, ny, sig)
                pendingSignature = null
                onSignatureStamped?.invoke()
            }
            return true
        }

        if (textStampMode) {
            if (event.actionMasked == MotionEvent.ACTION_UP) {
                onRequestTextStamp?.invoke(nx, ny)
            }
            return true
        }

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                activePoints = mutableListOf(nx to ny)
                invalidate()
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                activePoints?.add(nx to ny)
                invalidate()
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                val pts = activePoints
                activePoints = null
                if (pts != null && pts.size >= 2) {
                    val stroke = InkStroke(
                        points = pts.toList(),
                        colorInt = activeColor,
                        widthNorm = if (activeHighlighter) 0.028f else activeWidthNorm,
                        isHighlighter = activeHighlighter,
                    )
                    strokesByPage.getOrPut(currentPage) { mutableListOf() }.add(stroke)
                    undoStack.add(currentPage to false)
                    onStrokesChanged?.invoke()
                }
                invalidate()
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val rect = resolveBounds()
        strokesByPage[currentPage]?.forEach { s ->
            drawStroke(canvas, rect, s.points, s.colorInt, s.widthNorm, s.isHighlighter)
        }
        val live = activePoints
        if (live != null && live.size >= 2) {
            drawStroke(
                canvas,
                rect,
                live,
                activeColor,
                if (activeHighlighter) 0.028f else activeWidthNorm,
                activeHighlighter,
            )
        }
        stampsByPage[currentPage]?.forEach { st ->
            textPaint.color = st.colorInt
            textPaint.textSize = (st.fontSizeNorm * rect.width()).coerceIn(18f, 96f)
            canvas.drawText(
                st.text,
                rect.left + st.xNorm * rect.width(),
                rect.top + st.yNorm * rect.height(),
                textPaint,
            )
        }
    }

    private fun drawStroke(
        canvas: Canvas,
        rect: RectF,
        pts: List<Pair<Float, Float>>,
        colorInt: Int,
        widthNorm: Float,
        isHighlighter: Boolean,
    ) {
        if (pts.size < 2) return
        paint.color = colorInt
        paint.alpha = if (isHighlighter) 96 else 255
        paint.strokeWidth = (widthNorm * rect.width()).coerceIn(3f, 72f)
        path.reset()
        path.moveTo(rect.left + pts[0].first * rect.width(), rect.top + pts[0].second * rect.height())
        for (i in 1 until pts.size) {
            path.lineTo(rect.left + pts[i].first * rect.width(), rect.top + pts[i].second * rect.height())
        }
        canvas.drawPath(path, paint)
    }
}
