// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.android.material.bottomsheet.BottomSheetDialog

/**
 * On-device 100% offline PDF tool chooser bottom sheet extracted from [MainActivity].
 */
internal object OfflineToolsSheet {

    interface Host {
        val activity: Activity
        fun dp(v: Int): Int
        fun onNeuralScan()
        fun onCameraScan()
        fun onPhotosToPdf()
        fun onMergePdfs()
        fun onSplitPdf()
        fun onCompressPdf()
        fun onProtectPdf()
        fun onOcrPdf()
        fun onWatermarkPdf()
    }

    fun show(host: Host) {
        val act = host.activity
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(host.dp(20), host.dp(16), host.dp(20), host.dp(24))
        }
        container.addView(View(act).apply {
            background = UiTokens.shapeBg(act, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(host.dp(40), host.dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, host.dp(14))
            }
        })
        container.addView(TextView(act).apply {
            text = "Offline PDF Tools"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(4))
        })
        container.addView(TextView(act).apply {
            text = "100% on-device — zero uploads, works in Airplane Mode."
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(14))
        })

        fun addToolCard(iconRes: Int, title: String, subtitle: String, accentHex: String, onClick: () -> Unit) {
            val card = LinearLayout(act).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 14, UiTokens.BORDER_SUBTLE)
                setPadding(host.dp(14), host.dp(14), host.dp(14), host.dp(14))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, host.dp(5), 0, host.dp(5)) }
                setOnClickListener {
                    sheet.dismiss()
                    onClick()
                }
            }
            card.addView(ImageView(act).apply {
                setImageResource(iconRes)
                imageTintList = ColorStateList.valueOf(UiTokens.color(accentHex))
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                layoutParams = LinearLayout.LayoutParams(host.dp(24), host.dp(24)).apply { setMargins(0, 0, host.dp(14), 0) }
            })
            val col = LinearLayout(act).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            col.addView(TextView(act).apply {
                text = title
                textSize = 15f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(accentHex))
            })
            col.addView(TextView(act).apply {
                text = subtitle
                textSize = 12.5f
                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                setPadding(0, host.dp(2), 0, 0)
            })
            card.addView(col)
            container.addView(card)
        }

        addToolCard(
            R.drawable.ic_zpdf_camera,
            "Pro Neural Document Scanner",
            "On-device AI edge detection, Auto-Snap, shadow/finger removal & multi-page PDF",
            UiTokens.BRAND_SOFT,
        ) { host.onNeuralScan() }
        addToolCard(
            R.drawable.ic_zpdf_camera,
            "Built-In Offline Scanner (Zero-GMS)",
            "CameraX live edges, Auto-Snap, 2.5x magnifier crop & shadow-free B&W filters",
            UiTokens.ACCENT_BLUE,
        ) { host.onCameraScan() }
        addToolCard(
            R.drawable.ic_zpdf_grid,
            "Photos to PDF",
            "Combine multiple gallery images into a single PDF",
            UiTokens.ACCENT_BLUE,
        ) { host.onPhotosToPdf() }
        addToolCard(
            R.drawable.ic_zpdf_tools,
            "Merge PDFs",
            "Combine 2 or more PDF files into one document",
            UiTokens.ACCENT_GREEN,
        ) { host.onMergePdfs() }
        addToolCard(
            R.drawable.ic_zpdf_edit,
            "Split / Extract Pages",
            "Extract specific pages (e.g. 1-3, 5) into a new PDF",
            UiTokens.ACCENT_AMBER,
        ) { host.onSplitPdf() }
        addToolCard(
            R.drawable.ic_zpdf_tools,
            "Compress / Shrink PDF",
            "Reduce PDF file size 100% offline by optimizing images",
            UiTokens.ACCENT_GREEN,
        ) { host.onCompressPdf() }
        addToolCard(
            R.drawable.ic_zpdf_settings,
            "Password-Protect PDF (AES-256)",
            "Encrypt any PDF with a strong password on-device",
            UiTokens.BRAND_SOFT,
        ) { host.onProtectPdf() }
        addToolCard(
            R.drawable.ic_zpdf_search,
            "Make Searchable (On-Device OCR)",
            "Embed invisible selectable text layer into scanned PDFs 100% offline",
            UiTokens.ACCENT_GREEN,
        ) { host.onOcrPdf() }
        addToolCard(
            R.drawable.ic_zpdf_edit,
            "Add Diagonal Watermark",
            "Stamp CONFIDENTIAL / DRAFT watermark across all pages offline",
            UiTokens.ACCENT_AMBER,
        ) { host.onWatermarkPdf() }

        val scroll = ScrollView(act).apply { addView(container) }
        sheet.setContentView(scroll)
        sheet.show()
    }
}
