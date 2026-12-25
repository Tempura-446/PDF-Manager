// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlin.math.max

internal class BookshelfAdapter(
    private val context: Context,
    private val dp: (Int) -> Int,
    private val onOpen: (Uri) -> Unit,
    private val onSendToDesktop: (Uri) -> Unit,
    private val onLibraryChanged: () -> Unit,
) : RecyclerView.Adapter<BookshelfAdapter.DocVH>() {

    private val ui get() = UiTokens.of(context)
    private var items: List<RecentDoc> = emptyList()

    fun submit(newItems: List<RecentDoc>) {
        items = newItems
        notifyDataSetChanged()
    }

    class DocVH(
        val card: LinearLayout,
        val thumb: ImageView,
        val badge: TextView,
        val title: TextView,
        val meta: TextView,
        val progFill: View,
        val progTrack: FrameLayout,
        val favBtn: ImageButton,
    ) : RecyclerView.ViewHolder(card)

    override fun getItemCount(): Int = items.size

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): DocVH {
        val card = LinearLayout(parent.context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.rippleBg(parent.context, ui.SURFACE_CARD, 14, ui.BORDER_SUBTLE)
            setPadding(dp(12), dp(12), dp(8), dp(12))
            layoutParams = RecyclerView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, dp(6), 0, dp(6)) }
        }

        val thumbFrame = FrameLayout(parent.context).apply {
            layoutParams = LinearLayout.LayoutParams(dp(56), dp(74)).apply { setMargins(0, 0, dp(14), 0) }
            background = UiTokens.shapeBg(parent.context, ui.BG_CANVAS, 8, ui.BORDER_SUBTLE)
        }
        val thumb = ImageView(parent.context).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            )
            scaleType = ImageView.ScaleType.CENTER_CROP
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        val badge = TextView(parent.context).apply {
            textSize = 10f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = UiTokens.shapeBg(parent.context, UiTokens.BRAND_PRIMARY, 4)
            setPadding(dp(5), dp(1), dp(5), dp(1))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.END,
            ).apply { setMargins(0, 0, dp(3), dp(3)) }
        }
        thumbFrame.addView(thumb)
        thumbFrame.addView(badge)

        val infoCol = LinearLayout(parent.context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val title = TextView(parent.context).apply {
            textSize = 15.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            maxLines = 2
            ellipsize = TextUtils.TruncateAt.END
        }
        val meta = TextView(parent.context).apply {
            textSize = 12.5f
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            setPadding(0, dp(4), 0, dp(8))
        }
        val progTrack = FrameLayout(parent.context).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(4),
            )
            background = UiTokens.shapeBg(parent.context, ui.BORDER_SUBTLE, 2)
        }
        val progFill = View(parent.context).apply {
            layoutParams = FrameLayout.LayoutParams(0, FrameLayout.LayoutParams.MATCH_PARENT)
            background = UiTokens.shapeBg(parent.context, UiTokens.BRAND_PRIMARY, 2)
        }
        progTrack.addView(progFill)
        infoCol.addView(title)
        infoCol.addView(meta)
        infoCol.addView(progTrack)

        val favBtn = UiTokens.iconButton(
            parent.context,
            iconRes = R.drawable.ic_zpdf_star_outline,
            contentDesc = context.getString(R.string.favorite),
            tintHex = ui.TEXT_MUTED,
            fillHex = ui.SURFACE_CARD,
            sizeDp = 48,
            iconPaddingDp = 12,
        ) {}

        card.addView(thumbFrame)
        card.addView(infoCol)
        card.addView(favBtn)
        return DocVH(card, thumb, badge, title, meta, progFill, progTrack, favBtn)
    }

    override fun onBindViewHolder(holder: DocVH, position: Int) {
        val doc = items[position]
        holder.title.text = doc.title
        holder.badge.text = doc.format
        val total = max(1, doc.totalPages)
        val pct = (((doc.currentPage + 1) * 100) / total).coerceIn(1, 100)
        holder.meta.text = if (doc.totalPages > 0) {
            context.getString(R.string.page_of, doc.currentPage + 1, doc.totalPages, pct)
        } else {
            doc.format
        }

        holder.progTrack.post {
            val trackW = holder.progTrack.width
            if (trackW > 0) {
                val fillW = (trackW * pct / 100).coerceAtLeast(dp(6))
                holder.progFill.layoutParams.width = fillW
                holder.progFill.requestLayout()
            }
        }

        holder.favBtn.setImageResource(
            if (doc.favorite) R.drawable.ic_zpdf_star_filled else R.drawable.ic_zpdf_star_outline
        )
        holder.favBtn.imageTintList = ColorStateList.valueOf(
            UiTokens.color(if (doc.favorite) ui.ACCENT_AMBER else ui.TEXT_MUTED)
        )
        holder.favBtn.contentDescription =
            if (doc.favorite) context.getString(R.string.favorite_remove, doc.title) else context.getString(R.string.favorite_add, doc.title)
        holder.favBtn.setOnClickListener {
            RecentDocsStore.toggleFavorite(context, doc.uri)
            onLibraryChanged()
        }

        val bmp = RecentDocsStore.loadThumbnail(context, doc.uri)
        if (bmp != null) holder.thumb.setImageBitmap(bmp)
        else holder.thumb.setImageDrawable(null)

        holder.card.setOnClickListener { onOpen(Uri.parse(doc.uri)) }
        holder.card.setOnLongClickListener {
            MaterialAlertDialogBuilder(context)
                .setTitle(doc.title)
                .setItems(
                    arrayOf(
                        context.getString(R.string.open),
                        context.getString(R.string.send_to_computer),
                        context.getString(if (doc.favorite) R.string.favorite_remove_it else R.string.favorite_add_it),
                        context.getString(R.string.library_remove),
                    )
                ) { _, which ->
                    when (which) {
                        0 -> onOpen(Uri.parse(doc.uri))
                        1 -> onSendToDesktop(Uri.parse(doc.uri))
                        2 -> {
                            RecentDocsStore.toggleFavorite(context, doc.uri)
                            onLibraryChanged()
                        }
                        3 -> {
                            RecentDocsStore.remove(context, doc.uri)
                            onLibraryChanged()
                            Toast.makeText(context, context.getString(R.string.library_removed), Toast.LENGTH_SHORT).show()
                        }
                    }
                }
                .show()
            true
        }
    }

    override fun onViewRecycled(holder: DocVH) {
        holder.thumb.setImageDrawable(null)
        super.onViewRecycled(holder)
    }
}
