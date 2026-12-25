// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ColorMatrixColorFilter
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import java.util.concurrent.ExecutorService
import java.util.concurrent.atomic.AtomicInteger

internal interface ReaderAdapterHost {
    val activity: Activity
    /** What views, sheets and questions are built with; it has the page's day or night. */
    val skin: Context
    val renderExecutor: ExecutorService
    val docLock: Any
    val document: OfflineDocument?
    val bitmapCache: PageBitmapCache
    val renderGen: AtomicInteger
    val pageCount: Int
    val pageIndex: Int
    val cropMargins: Boolean
    val rotationDeg: Int
    fun defaultPageWidthPx(): Int
    fun currentColorFilter(): ColorMatrixColorFilter?
    fun toggleBars()
    fun dp(v: Int): Int
    fun pillBg(fillHex: String, radiusPx: Float, strokeColor: String? = null): GradientDrawable
}

internal class VerticalPageAdapter(
    private val host: ReaderAdapterHost,
) : RecyclerView.Adapter<VerticalPageAdapter.PageVH>() {

    class PageVH(val frame: FrameLayout, val image: ImageView, val badge: TextView) :
        RecyclerView.ViewHolder(frame) {
        var boundPage = -1
    }

    override fun getItemCount(): Int = host.pageCount

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): PageVH {
        val dm = parent.resources.displayMetrics
        val frame = FrameLayout(parent.context).apply {
            layoutParams = RecyclerView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(host.dp(6), host.dp(5), host.dp(6), host.dp(5)) }
        }
        val img = ImageView(parent.context).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
            )
            adjustViewBounds = true
            scaleType = ImageView.ScaleType.FIT_CENTER
            minimumHeight = (dm.widthPixels * 1.25f).toInt()
            setOnClickListener { host.toggleBars() }
        }
        val badge = TextView(parent.context).apply {
            textSize = 10.5f
            setTextColor(Color.parseColor("#D1D5DB"))
            background = host.pillBg("#B3111318", host.dp(6).toFloat())
            setPadding(host.dp(7), host.dp(2), host.dp(7), host.dp(2))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.END,
            ).apply { setMargins(0, 0, host.dp(8), host.dp(8)) }
        }
        frame.addView(img)
        frame.addView(badge)
        return PageVH(frame, img, badge)
    }

    override fun onBindViewHolder(holder: PageVH, position: Int) {
        holder.boundPage = position
        holder.badge.text = "${position + 1}"
        holder.frame.setBackgroundColor(UiTokens.color(UiTokens.of(host.skin).SURFACE_CARD))
        holder.image.colorFilter = host.currentColorFilter()

        val targetW = host.defaultPageWidthPx()
        val widthBucket = (targetW / 120) * 120
        val k = host.bitmapCache.key(position, widthBucket, host.cropMargins, host.rotationDeg)
        val cached = host.bitmapCache.get(k)
        if (cached != null) {
            holder.image.setImageBitmap(cached)
            return
        }
        holder.image.setImageDrawable(null)
        val gen = host.renderGen.get()
        if (host.renderExecutor.isShutdown) return
        host.renderExecutor.execute {
            if (gen != host.renderGen.get() || holder.boundPage != position) return@execute
            val bmp = synchronized(host.docLock) {
                if (gen != host.renderGen.get() || holder.boundPage != position) null
                else host.document?.renderPage(position, targetW, cropMargins = host.cropMargins, rotationDeg = host.rotationDeg)
            } ?: return@execute
            host.bitmapCache.put(k, bmp)
            host.activity.runOnUiThread {
                if (!host.activity.isFinishing && !host.activity.isDestroyed &&
                    gen == host.renderGen.get() && holder.boundPage == position && !bmp.isRecycled
                ) {
                    holder.image.setImageBitmap(bmp)
                    holder.image.colorFilter = host.currentColorFilter()
                }
            }
        }
    }

    override fun onViewRecycled(holder: PageVH) {
        holder.boundPage = -1
        holder.image.setImageDrawable(null)
        super.onViewRecycled(holder)
    }
}

internal class ThumbnailGridAdapter(
    private val host: ReaderAdapterHost,
    private val ops: List<PageOrganizeOp>,
    private val isOrganizeMode: () -> Boolean,
    private val onSelect: (Int) -> Unit,
) : RecyclerView.Adapter<ThumbnailGridAdapter.ThumbVH>() {

    class ThumbVH(val card: LinearLayout, val img: ImageView, val lbl: TextView) :
        RecyclerView.ViewHolder(card) {
        var boundPage = -1
    }

    override fun getItemCount(): Int = ops.size

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ThumbVH {
        val card = LinearLayout(parent.context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(host.dp(4), host.dp(4), host.dp(4), host.dp(6))
            layoutParams = RecyclerView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(host.dp(4), host.dp(4), host.dp(4), host.dp(4)) }
        }
        val img = ImageView(parent.context).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                host.dp(140),
            )
            scaleType = ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(UiTokens.color(UiTokens.of(host.skin).BG_CANVAS))
        }
        val lbl = TextView(parent.context).apply {
            textSize = 11.5f
            gravity = Gravity.CENTER
            setPadding(0, host.dp(4), 0, 0)
        }
        card.addView(img)
        card.addView(lbl)
        return ThumbVH(card, img, lbl)
    }

    override fun onBindViewHolder(holder: ThumbVH, position: Int) {
        val op = ops[position]
        val srcPage = op.sourcePageIndex
        val totalRot = (host.rotationDeg + op.extraRotationDeg) % 360
        holder.boundPage = position
        val isCurrent = (!isOrganizeMode() && srcPage == host.pageIndex)
        val ui = UiTokens.of(host.skin)
        holder.card.background = host.pillBg(
            ui.SURFACE_ELEVATED,
            host.dp(10).toFloat(),
            strokeColor = when {
                isOrganizeMode() -> ui.ACCENT_BLUE
                isCurrent -> UiTokens.BRAND_PRIMARY
                else -> ui.BORDER_SUBTLE
            }
        )
        holder.lbl.text = if (op.extraRotationDeg != 0) {
            host.activity.getString(R.string.page_rotated, position + 1, op.extraRotationDeg)
        } else {
            host.activity.getString(R.string.page_n, position + 1)
        }
        holder.lbl.setTextColor(
            UiTokens.color(
                when {
                    isOrganizeMode() -> ui.ACCENT_BLUE
                    isCurrent -> ui.BRAND_SOFT
                    else -> ui.TEXT_SECONDARY
                }
            )
        )
        holder.card.setOnClickListener { onSelect(position) }

        val thumbKey = host.bitmapCache.key(srcPage, 240, crop = false, rot = totalRot)
        val cached = host.bitmapCache.get(thumbKey)
        if (cached != null) {
            holder.img.setImageBitmap(cached)
            return
        }
        holder.img.setImageDrawable(null)
        val gen = host.renderGen.get()
        if (host.renderExecutor.isShutdown) return
        host.renderExecutor.execute {
            if (gen != host.renderGen.get() || holder.boundPage != position) return@execute
            val bmp: Bitmap = synchronized(host.docLock) {
                if (gen != host.renderGen.get() || holder.boundPage != position) null
                else host.document?.renderPage(srcPage, 240, cropMargins = false, rotationDeg = totalRot)
            } ?: return@execute
            host.bitmapCache.put(thumbKey, bmp)
            host.activity.runOnUiThread {
                if (!host.activity.isFinishing && !host.activity.isDestroyed &&
                    gen == host.renderGen.get() && holder.boundPage == position && !bmp.isRecycled
                ) {
                    holder.img.setImageBitmap(bmp)
                }
            }
        }
    }

    override fun onViewRecycled(holder: ThumbVH) {
        holder.boundPage = -1
        holder.img.setImageDrawable(null)
        super.onViewRecycled(holder)
    }
}
