// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Matrix
import android.graphics.RectF
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.widget.ImageView
import kotlin.math.abs
import kotlin.math.min

/**
 * Pro pinch-to-zoom, clamped pan, smart double-tap (1x <-> 2.5x at tap point),
 * high-DPI zoom callback, center-tap fullscreen toggle, and swipe-to-turn ImageView.
 */
internal class ZoomPdfImageView(context: Context) : ImageView(context) {
    var onSwipePage: ((Int) -> Unit)? = null
    var onCenterTap: (() -> Unit)? = null
    var onZoomSettled: ((Float) -> Unit)? = null

    private val imgMatrix = Matrix()
    private val matVals = FloatArray(9)
    private var baseScale = 1f
    private var currentScale = 1f
    private var lastX = 0f
    private var lastY = 0f
    private var dragging = false
    private var currentBitmap: Bitmap? = null

    private val scaleDetector = ScaleGestureDetector(
        context,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                val next = (currentScale * detector.scaleFactor).coerceIn(1f, 5f)
                val applied = next / currentScale
                currentScale = next
                imgMatrix.postScale(applied, applied, detector.focusX, detector.focusY)
                clampTranslation()
                imageMatrix = imgMatrix
                return true
            }

            override fun onScaleEnd(detector: ScaleGestureDetector) {
                onZoomSettled?.invoke(currentScale)
            }
        }
    )

    private val gestureDetector = GestureDetector(
        context,
        object : GestureDetector.SimpleOnGestureListener() {
            override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
                onCenterTap?.invoke()
                return true
            }

            override fun onDoubleTap(e: MotionEvent): Boolean {
                if (currentScale > 1.15f) {
                    fitToView()
                } else {
                    val target = 2.5f
                    val applied = target / currentScale
                    currentScale = target
                    imgMatrix.postScale(applied, applied, e.x, e.y)
                    clampTranslation()
                    imageMatrix = imgMatrix
                    onZoomSettled?.invoke(currentScale)
                }
                return true
            }

            override fun onFling(
                e1: MotionEvent?,
                e2: MotionEvent,
                velocityX: Float,
                velocityY: Float
            ): Boolean {
                if (e1 == null || currentScale > 1.05f) return false
                val dx = e2.x - e1.x
                val dy = e2.y - e1.y
                if (abs(dx) > 90f && abs(dx) > abs(dy) * 1.4f && abs(velocityX) > 220f) {
                    onSwipePage?.invoke(if (dx < 0f) 1 else -1)
                    return true
                }
                return false
            }
        }
    )

    init {
        scaleType = ScaleType.MATRIX
    }

    fun setPageBitmap(bmp: Bitmap, resetZoom: Boolean = true) {
        if (bmp.isRecycled) return
        val prevScale = currentScale
        val prevBmp = currentBitmap
        var normCx = 0.5f
        var normCy = 0.5f
        var hadPan = false
        if (!resetZoom && prevScale > 1.05f && prevBmp != null && !prevBmp.isRecycled &&
            prevBmp.width > 0 && prevBmp.height > 0 && width > 0 && height > 0
        ) {
            val inv = Matrix()
            if (imgMatrix.invert(inv)) {
                val centerPt = floatArrayOf(width / 2f, height / 2f)
                inv.mapPoints(centerPt)
                normCx = (centerPt[0] / prevBmp.width.toFloat()).coerceIn(0f, 1f)
                normCy = (centerPt[1] / prevBmp.height.toFloat()).coerceIn(0f, 1f)
                hadPan = true
            }
        }
        currentBitmap = bmp
        setImageBitmap(bmp)
        if (resetZoom || prevScale <= 1.05f) {
            fitToView()
        } else {
            // Preserve current zoom ratio AND exact pan offset when swapping in a higher-DPI bitmap
            fitToView()
            val applied = prevScale.coerceIn(1f, 5f)
            currentScale = applied
            imgMatrix.postScale(applied, applied, width / 2f, height / 2f)
            if (hadPan && bmp.width > 0 && bmp.height > 0) {
                val targetPt = floatArrayOf(normCx * bmp.width.toFloat(), normCy * bmp.height.toFloat())
                imgMatrix.mapPoints(targetPt)
                imgMatrix.postTranslate(width / 2f - targetPt[0], height / 2f - targetPt[1])
            }
            clampTranslation()
            imageMatrix = imgMatrix
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        fitToView()
    }

    fun getDisplayedPageRect(): RectF? {
        val bmp = currentBitmap ?: return null
        if (bmp.isRecycled || bmp.width <= 0 || bmp.height <= 0) return null
        val r = RectF(0f, 0f, bmp.width.toFloat(), bmp.height.toFloat())
        imgMatrix.mapRect(r)
        return r
    }

    private fun fitToView() {
        val bmp = currentBitmap ?: return
        if (bmp.isRecycled || width <= 0 || height <= 0 || bmp.width <= 0 || bmp.height <= 0) return
        baseScale = min(width.toFloat() / bmp.width.toFloat(), height.toFloat() / bmp.height.toFloat())
        val dx = (width - bmp.width * baseScale) / 2f
        val dy = (height - bmp.height * baseScale) / 2f
        imgMatrix.reset()
        imgMatrix.postScale(baseScale, baseScale)
        imgMatrix.postTranslate(dx, dy)
        currentScale = 1f
        imageMatrix = imgMatrix
    }

    private fun clampTranslation() {
        val bmp = currentBitmap ?: return
        if (bmp.isRecycled || width <= 0 || height <= 0) return
        imgMatrix.getValues(matVals)
        val sx = matVals[Matrix.MSCALE_X]
        val tx = matVals[Matrix.MTRANS_X]
        val ty = matVals[Matrix.MTRANS_Y]
        val contentW = bmp.width * sx
        val contentH = bmp.height * sx

        val newTx = if (contentW <= width) {
            (width - contentW) / 2f
        } else {
            tx.coerceIn(width - contentW, 0f)
        }
        val newTy = if (contentH <= height) {
            (height - contentH) / 2f
        } else {
            ty.coerceIn(height - contentH, 0f)
        }
        imgMatrix.postTranslate(newTx - tx, newTy - ty)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)
        gestureDetector.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                lastX = event.x
                lastY = event.y
                dragging = true
            }
            MotionEvent.ACTION_MOVE -> {
                if (dragging && !scaleDetector.isInProgress && currentScale > 1.01f) {
                    imgMatrix.postTranslate(event.x - lastX, event.y - lastY)
                    clampTranslation()
                    imageMatrix = imgMatrix
                }
                lastX = event.x
                lastY = event.y
            }
            MotionEvent.ACTION_POINTER_UP -> {
                val liftedIdx = event.actionIndex
                val remainIdx = if (liftedIdx == 0) 1 else 0
                if (remainIdx < event.pointerCount) {
                    lastX = event.getX(remainIdx)
                    lastY = event.getY(remainIdx)
                } else {
                    dragging = false
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> dragging = false
        }
        return true
    }
}
