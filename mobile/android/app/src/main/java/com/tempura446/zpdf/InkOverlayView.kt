// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View

/**
 * Interactive translucent freehand drawing & highlighter overlay anchored to the
 * displayed PDF page's exact screen bounds [pageRect], storing strokes in
 * resolution-independent normalized [0..1] coordinates for lossless PDF burning.
 */
class InkOverlayView(context: Context) : View(context) {

    var activeColor: Int = Color.parseColor("#EF4444")
    var activeHighlighter: Boolean = false
    var activeWidthNorm: Float = 0.0055f // ~3.3pt on US Letter; highlighter uses 0.028f

    var pageRectProvider: (() -> RectF?)? = null
    var onStrokesChanged: (() -> Unit)? = null

    private val strokesByPage = LinkedHashMap<Int, MutableList<InkStroke>>()
    private var currentPage: Int = 0

    private var activePoints: MutableList<Pair<Float, Float>>? = null
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val path = Path()

    fun setCurrentPage(pageIdx: Int) {
        currentPage = pageIdx
        activePoints = null
        invalidate()
    }

    fun getAllStrokes(): Map<Int, List<InkStroke>> =
        strokesByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun hasAnyStrokes(): Boolean = strokesByPage.values.any { it.isNotEmpty() }

    fun undoLastStroke(): Boolean {
        val list = strokesByPage[currentPage] ?: return false
        if (list.isEmpty()) return false
        list.removeAt(list.size - 1)
        invalidate()
        onStrokesChanged?.invoke()
        return true
    }

    fun clearCurrentPage() {
        strokesByPage[currentPage]?.clear()
        activePoints = null
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun clearAll() {
        strokesByPage.clear()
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
        val saved = strokesByPage[currentPage]
        if (saved != null) {
            for (s in saved) {
                drawStroke(canvas, rect, s.points, s.colorInt, s.widthNorm, s.isHighlighter)
            }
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
