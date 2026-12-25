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
    var stickyNoteMode: Boolean = false
    var redactMode: Boolean = false
    var pendingSignature: SavedSignature? = null
    var activeWidthNorm: Float = 0.0055f

    var pageRectProvider: (() -> RectF?)? = null
    var onStrokesChanged: (() -> Unit)? = null
    var onRequestTextStamp: ((Float, Float) -> Unit)? = null
    var onRequestStickyNote: ((Float, Float) -> Unit)? = null
    var onSignatureStamped: (() -> Unit)? = null

    private val strokesByPage = LinkedHashMap<Int, MutableList<InkStroke>>()
    private val stampsByPage = LinkedHashMap<Int, MutableList<TextStamp>>()
    private val notesByPage = LinkedHashMap<Int, MutableList<StickyNote>>()
    private val redactionsByPage = LinkedHashMap<Int, MutableList<RedactionBox>>()
    // Undo kind: 0 = stroke, 1 = text stamp, 2 = sticky note, 3 = redaction box
    private val undoStack = ArrayList<Pair<Int, Int>>()
    private var currentPage: Int = 0

    private var activePoints: MutableList<Pair<Float, Float>>? = null
    private var activeRedactStart: Pair<Float, Float>? = null
    private var activeRedactEnd: Pair<Float, Float>? = null

    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    }
    private val noteFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = Color.parseColor("#FACC15")
    }
    private val noteBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 3f
        color = Color.parseColor("#A16207")
    }
    private val redactFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = Color.BLACK
    }
    private val redactBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 4f
        color = Color.parseColor("#EF4444")
    }
    private val path = Path()

    fun setCurrentPage(pageIdx: Int) {
        currentPage = pageIdx
        activePoints = null
        activeRedactStart = null
        activeRedactEnd = null
        invalidate()
    }

    fun addTextStamp(xNorm: Float, yNorm: Float, text: String) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val stamp = TextStamp(xNorm, yNorm, clean, activeColor)
        stampsByPage.getOrPut(currentPage) { mutableListOf() }.add(stamp)
        undoStack.add(currentPage to 1)
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun addStickyNote(xNorm: Float, yNorm: Float, text: String) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val note = StickyNote(xNorm, yNorm, clean)
        notesByPage.getOrPut(currentPage) { mutableListOf() }.add(note)
        undoStack.add(currentPage to 2)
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
            undoStack.add(currentPage to 0)
        }
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun getAllStrokes(): Map<Int, List<InkStroke>> =
        strokesByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun getAllTextStamps(): Map<Int, List<TextStamp>> =
        stampsByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun getAllStickyNotes(): Map<Int, List<StickyNote>> =
        notesByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun getAllRedactions(): Map<Int, List<RedactionBox>> =
        redactionsByPage.filterValues { it.isNotEmpty() }.mapValues { it.value.toList() }

    fun hasAnyStrokes(): Boolean =
        strokesByPage.values.any { it.isNotEmpty() } ||
            stampsByPage.values.any { it.isNotEmpty() } ||
            notesByPage.values.any { it.isNotEmpty() } ||
            redactionsByPage.values.any { it.isNotEmpty() }

    /** Everything drawn, typed, pinned or covered so far. */
    internal fun marks() = InkMarks(getAllStrokes(), getAllTextStamps(), getAllStickyNotes(), getAllRedactions())

    /** Put back [marks] taken earlier (what's here now goes). */
    internal fun restore(marks: InkMarks) {
        clearAll()
        fun <T> put(from: Map<Int, List<T>>, to: MutableMap<Int, MutableList<T>>, kind: Int) {
            for ((page, items) in from) {
                to[page] = items.toMutableList()
                repeat(items.size) { undoStack.add(page to kind) }
            }
        }
        put(marks.strokes, strokesByPage, 0)
        put(marks.stamps, stampsByPage, 1)
        put(marks.notes, notesByPage, 2)
        put(marks.redactions, redactionsByPage, 3)
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun undoLastStroke(): Boolean {
        val idx = undoStack.indexOfLast { it.first == currentPage }
        if (idx >= 0) {
            val (_, kind) = undoStack.removeAt(idx)
            when (kind) {
                0 -> strokesByPage[currentPage]?.let { if (it.isNotEmpty()) it.removeAt(it.size - 1) }
                1 -> stampsByPage[currentPage]?.let { if (it.isNotEmpty()) it.removeAt(it.size - 1) }
                2 -> notesByPage[currentPage]?.let { if (it.isNotEmpty()) it.removeAt(it.size - 1) }
                3 -> redactionsByPage[currentPage]?.let { if (it.isNotEmpty()) it.removeAt(it.size - 1) }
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
        notesByPage[currentPage]?.clear()
        redactionsByPage[currentPage]?.clear()
        undoStack.removeAll { it.first == currentPage }
        activePoints = null
        activeRedactStart = null
        activeRedactEnd = null
        invalidate()
        onStrokesChanged?.invoke()
    }

    fun clearAll() {
        strokesByPage.clear()
        stampsByPage.clear()
        notesByPage.clear()
        redactionsByPage.clear()
        undoStack.clear()
        activePoints = null
        activeRedactStart = null
        activeRedactEnd = null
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

        if (stickyNoteMode) {
            if (event.actionMasked == MotionEvent.ACTION_UP) {
                onRequestStickyNote?.invoke(nx, ny)
            }
            return true
        }

        if (textStampMode) {
            if (event.actionMasked == MotionEvent.ACTION_UP) {
                onRequestTextStamp?.invoke(nx, ny)
            }
            return true
        }

        if (redactMode) {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    activeRedactStart = nx to ny
                    activeRedactEnd = nx to ny
                    invalidate()
                    return true
                }
                MotionEvent.ACTION_MOVE -> {
                    activeRedactEnd = nx to ny
                    invalidate()
                    return true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    val s = activeRedactStart
                    val e = activeRedactEnd
                    activeRedactStart = null
                    activeRedactEnd = null
                    if (s != null && e != null) {
                        val l = minOf(s.first, e.first)
                        val t = minOf(s.second, e.second)
                        val r = maxOf(s.first, e.first)
                        val b = maxOf(s.second, e.second)
                        if ((r - l) > 0.015f && (b - t) > 0.01f) {
                            redactionsByPage.getOrPut(currentPage) { mutableListOf() }
                                .add(RedactionBox(l, t, r, b))
                            undoStack.add(currentPage to 3)
                            onStrokesChanged?.invoke()
                        }
                    }
                    invalidate()
                    return true
                }
            }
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
                    undoStack.add(currentPage to 0)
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
        notesByPage[currentPage]?.forEach { note ->
            val cx = rect.left + note.xNorm * rect.width()
            val cy = rect.top + note.yNorm * rect.height()
            val sz = (rect.width() * 0.042f).coerceIn(22f, 44f)
            val box = RectF(cx - sz / 2f, cy - sz / 2f, cx + sz / 2f, cy + sz / 2f)
            canvas.drawRoundRect(box, 6f, 6f, noteFillPaint)
            canvas.drawRoundRect(box, 6f, 6f, noteBorderPaint)
            textPaint.color = Color.parseColor("#713F12")
            textPaint.textSize = sz * 0.52f
            canvas.drawText("N", cx - sz * 0.18f, cy + sz * 0.18f, textPaint)
        }
        redactionsByPage[currentPage]?.forEach { rb ->
            val box = RectF(
                rect.left + rb.leftNorm * rect.width(),
                rect.top + rb.topNorm * rect.height(),
                rect.left + rb.rightNorm * rect.width(),
                rect.top + rb.bottomNorm * rect.height(),
            )
            canvas.drawRect(box, redactFillPaint)
            canvas.drawRect(box, redactBorderPaint)
        }
        val rs = activeRedactStart
        val re = activeRedactEnd
        if (rs != null && re != null) {
            val box = RectF(
                rect.left + minOf(rs.first, re.first) * rect.width(),
                rect.top + minOf(rs.second, re.second) * rect.height(),
                rect.left + maxOf(rs.first, re.first) * rect.width(),
                rect.top + maxOf(rs.second, re.second) * rect.height(),
            )
            canvas.drawRect(box, redactFillPaint)
            canvas.drawRect(box, redactBorderPaint)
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
