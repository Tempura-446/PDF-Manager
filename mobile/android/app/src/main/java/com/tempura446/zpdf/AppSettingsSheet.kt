// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import com.google.android.material.bottomsheet.BottomSheetDialog

/**
 * App Settings & Software Updates bottom sheet extracted from [MainActivity].
 */
internal object AppSettingsSheet {

    interface Host {
        val activity: Activity
        val latestUpdateInfo: UpdateInfo?
        fun dp(v: Int): Int
        fun savedServerUrl(): String?
        fun refreshLibrary()
        fun startUpdateCheck(showToastIfUpToDate: Boolean, onDone: ((UpdateInfo?) -> Unit)?)
        fun installUpdate(info: UpdateInfo, statusTextView: TextView? = null)
        fun openExternalUrl(url: String)
        fun openServerUrlPrompt(prefillUrl: String? = null, prefillName: String? = null)
        fun reopenAppSettingsSheet()
    }

    fun show(host: Host) {
        val act = host.activity
        val sheet = BottomSheetDialog(act)
        val scroll = ScrollView(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(host.dp(20), host.dp(16), host.dp(20), host.dp(28))
        }
        container.addView(View(act).apply {
            background = UiTokens.shapeBg(act, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(host.dp(40), host.dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, host.dp(14))
            }
        })
        container.addView(TextView(act).apply {
            text = "App Settings & Updates"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(14))
        })

        fun secHdr(label: String): TextView = TextView(act).apply {
            text = label
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            setPadding(0, host.dp(10), 0, host.dp(8))
        }

        // 1. Version & Software Updates Card
        container.addView(secHdr("Software Updates"))
        val curVer = UpdateChecker.currentVersionName(act)
        val updateCard = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            background = UiTokens.shapeBg(act, UiTokens.SURFACE_ELEVATED, 14, UiTokens.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(14), host.dp(14), host.dp(14))
        }
        val verTitle = TextView(act).apply {
            text = "ZPDF Android v$curVer"
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
        }
        val verStatus = TextView(act).apply {
            val info = host.latestUpdateInfo
            text = when {
                info != null && info.isUpdateAvailable -> "Update available: v${info.latestVersion}"
                info != null -> "Up to date (latest: v${info.latestVersion})"
                else -> "Checks GitHub Releases (ZPDF-releases) with zero telemetry."
            }
            textSize = 12.5f
            setTextColor(
                UiTokens.color(
                    if (host.latestUpdateInfo?.isUpdateAvailable == true) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY
                )
            )
            setPadding(0, host.dp(4), 0, host.dp(12))
        }
        val updateBtnsRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        val releasesBtn = TextView(act).apply {
            text = if (host.latestUpdateInfo?.isUpdateAvailable == true) "Install Update" else "Releases"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_CARD, 10, UiTokens.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                val info = host.latestUpdateInfo
                if (info != null && info.isUpdateAvailable) {
                    host.installUpdate(info, verStatus)
                } else {
                    host.openExternalUrl(UpdateChecker.RELEASES_WEB_URL)
                }
            }
        }
        val checkBtn = TextView(act).apply {
            text = "Check for Updates"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.BRAND_PRIMARY, 10)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(8), 0)
            }
            setOnClickListener {
                verStatus.text = "Checking GitHub Releases…"
                host.startUpdateCheck(true) { info ->
                    if (!sheet.isShowing) return@checkUpdatesAsync
                    verStatus.text = when {
                        info == null -> "Offline or unreachable — try again when connected."
                        info.isUpdateAvailable -> "Update available: v${info.latestVersion} — tap Install Update!"
                        else -> "Up to date (v${info.currentVersion})."
                    }
                    verStatus.setTextColor(
                        UiTokens.color(
                            if (info?.isUpdateAvailable == true) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY
                        )
                    )
                    releasesBtn.text = if (info?.isUpdateAvailable == true) "Install Update" else "Releases"
                }
            }
        }
        updateBtnsRow.addView(checkBtn)
        updateBtnsRow.addView(releasesBtn)
        updateCard.addView(verTitle)
        updateCard.addView(verStatus)
        updateCard.addView(updateBtnsRow)
        container.addView(updateCard)

        val autoCheckToggle = TextView(act).apply {
            var enabled = UpdateChecker.isAutoCheckEnabled(act)
            fun sync() {
                text = if (enabled) "Auto-check for updates daily: ON" else "Auto-check for updates daily: OFF"
                setTextColor(UiTokens.color(if (enabled) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
            }
            sync()
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, host.dp(8), 0, host.dp(6)) }
            setOnClickListener {
                enabled = !enabled
                UpdateChecker.setAutoCheckEnabled(act, enabled)
                sync()
            }
        }
        container.addView(autoCheckToggle)

        // 2. Default Reader Preferences
        container.addView(secHdr("Default Reader Preferences"))
        val rPrefs = act.getSharedPreferences("zpdf_reader_prefs", Context.MODE_PRIVATE)
        val modeRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        val curMode = rPrefs.getInt("reading_mode", OfflinePdfActivity.MODE_VERTICAL)
        for ((lbl, mVal) in listOf(
            "Vertical" to OfflinePdfActivity.MODE_VERTICAL,
            "Page Flip" to OfflinePdfActivity.MODE_FLIP_LTR,
            "Manga RTL" to OfflinePdfActivity.MODE_MANGA_RTL,
        )) {
            val active = (curMode == mVal)
            modeRow.addView(TextView(act).apply {
                text = lbl
                textSize = 13f
                gravity = Gravity.CENTER
                minimumHeight = host.dp(44)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    act,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE,
                )
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(host.dp(3), 0, host.dp(3), 0)
                }
                setOnClickListener {
                    rPrefs.edit().putInt("reading_mode", mVal).apply()
                    sheet.dismiss()
                    host.reopenAppSettingsSheet()
                }
            })
        }
        container.addView(modeRow)

        val themeRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, host.dp(8), 0, host.dp(4)) }
        }
        val curTheme = rPrefs.getInt("theme_mode", OfflinePdfActivity.THEME_LIGHT)
        for ((lbl, tVal) in listOf(
            "Light" to OfflinePdfActivity.THEME_LIGHT,
            "Sepia" to OfflinePdfActivity.THEME_SEPIA,
            "Night" to OfflinePdfActivity.THEME_NIGHT,
            "AMOLED" to OfflinePdfActivity.THEME_AMOLED,
        )) {
            val active = (curTheme == tVal)
            themeRow.addView(TextView(act).apply {
                text = lbl
                textSize = 12.5f
                gravity = Gravity.CENTER
                minimumHeight = host.dp(44)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    act,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE,
                )
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(host.dp(3), 0, host.dp(3), 0)
                }
                setOnClickListener {
                    rPrefs.edit().putInt("theme_mode", tVal).apply()
                    sheet.dismiss()
                    host.reopenAppSettingsSheet()
                }
            })
        }
        container.addView(themeRow)

        // 3. Desktop LAN Companion
        container.addView(secHdr("Desktop LAN Companion"))
        val savedLan = host.savedServerUrl() ?: "Not configured"
        container.addView(TextView(act).apply {
            text = "Server: $savedLan (tap to edit)"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.ACCENT_BLUE))
            minimumHeight = host.dp(46)
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            setOnClickListener {
                sheet.dismiss()
                host.openServerUrlPrompt(null, null)
            }
        })

        // 4. Storage & Privacy
        container.addView(secHdr("Storage & Cache"))
        val cacheMb = String.format("%.1f MB", UpdateChecker.computeCacheBytes(act) / (1024.0 * 1024.0))
        val storageRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        storageRow.addView(TextView(act).apply {
            text = "Clear Cache ($cacheMb)"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(8), 0)
            }
            setOnClickListener {
                UpdateChecker.clearAppCache(act)
                host.refreshLibrary()
                Toast.makeText(act, "Cleared temporary cache & thumbnails.", Toast.LENGTH_SHORT).show()
                sheet.dismiss()
            }
        })
        storageRow.addView(TextView(act).apply {
            text = "Clear Recents"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.BRAND_SOFT))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                AlertDialog.Builder(act)
                    .setTitle("Clear Recent Library?")
                    .setMessage("This removes items from ZPDF's recent list (your actual files on storage are never deleted).")
                    .setPositiveButton("Clear") { _, _ ->
                        RecentDocsStore.clearAll(act)
                        host.refreshLibrary()
                        sheet.dismiss()
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        })
        container.addView(storageRow)

        container.addView(TextView(act).apply {
            text = "ZPDF is 100% offline-first, ad-free, and private. Your documents never leave your device."
            textSize = 12f
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            gravity = Gravity.CENTER
            setPadding(0, host.dp(16), 0, 0)
        })

        scroll.addView(container)
        sheet.setContentView(scroll)
        sheet.show()
    }
}
