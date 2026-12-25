// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.text.format.Formatter
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatDelegate
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder

/**
 * The settings: updates, colours, language, how files open, the computer, and storage.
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
        fun openServerUrlPrompt(prefillUrl: String?, prefillName: String?)
    }

    fun show(host: Host): Dialog {
        val act = host.activity
        val ui = UiTokens.of(act)
        val sheet = BottomSheetDialog(act)
        val scroll = ScrollView(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(20), host.dp(16), host.dp(20), host.dp(28))
        }
        container.addView(View(act).apply {
            background = UiTokens.shapeBg(act, ui.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(host.dp(40), host.dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, host.dp(14))
            }
        })
        container.addView(TextView(act).apply {
            text = act.getString(R.string.settings)
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(14))
        })

        fun secHdr(label: String): TextView = TextView(act).apply {
            text = label
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
            setPadding(0, host.dp(10), 0, host.dp(8))
        }

        // 1. Version & Software Updates Card
        container.addView(secHdr(act.getString(R.string.updates)))
        val curVer = UpdateChecker.currentVersionName(act)
        val updateCard = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            background = UiTokens.shapeBg(act, ui.SURFACE_ELEVATED, 14, ui.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(14), host.dp(14), host.dp(14))
        }
        val verTitle = TextView(act).apply {
            text = act.getString(R.string.app_version, curVer)
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
        }
        val verStatus = TextView(act).apply {
            val info = host.latestUpdateInfo
            text = when {
                info != null && info.isUpdateAvailable -> act.getString(R.string.update_there, info.latestVersion)
                info != null -> act.getString(R.string.up_to_date_latest, info.latestVersion)
                else -> act.getString(R.string.update_source)
            }
            textSize = 12.5f
            setTextColor(
                UiTokens.color(
                    if (host.latestUpdateInfo?.isUpdateAvailable == true) ui.ACCENT_GREEN else ui.TEXT_SECONDARY
                )
            )
            setPadding(0, host.dp(4), 0, host.dp(12))
        }
        val updateBtnsRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        val releasesBtn = TextView(act).apply {
            text = if (host.latestUpdateInfo?.isUpdateAvailable == true) act.getString(R.string.update_install) else act.getString(R.string.update_versions)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, ui.SURFACE_CARD, 10, ui.BORDER_SUBTLE)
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
            text = act.getString(R.string.update_check)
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
                verStatus.text = act.getString(R.string.update_checking)
                host.startUpdateCheck(true) { info ->
                    if (!sheet.isShowing) return@startUpdateCheck
                    verStatus.text = when {
                        info == null -> act.getString(R.string.update_offline)
                        info.isUpdateAvailable -> act.getString(R.string.update_there, info.latestVersion)
                        else -> act.getString(R.string.up_to_date, info.currentVersion)
                    }
                    verStatus.setTextColor(
                        UiTokens.color(
                            if (info?.isUpdateAvailable == true) ui.ACCENT_GREEN else ui.TEXT_SECONDARY
                        )
                    )
                    releasesBtn.text = if (info?.isUpdateAvailable == true) act.getString(R.string.update_install) else act.getString(R.string.update_versions)
                }
            }
        }
        updateBtnsRow.addView(checkBtn)
        updateBtnsRow.addView(releasesBtn)
        updateCard.addView(verTitle)
        updateCard.addView(verStatus)
        updateCard.addView(UiTokens.evenHeight(updateBtnsRow))
        container.addView(updateCard)

        val autoCheckToggle = TextView(act).apply {
            var enabled = UpdateChecker.isAutoCheckEnabled(act)
            fun sync() {
                text = if (enabled) act.getString(R.string.update_daily_on) else act.getString(R.string.update_daily_off)
                setTextColor(UiTokens.color(if (enabled) ui.ACCENT_GREEN else ui.TEXT_SECONDARY))
            }
            sync()
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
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

        /** A row of buttons of which one is on. */
        fun choices(names: List<Int>, chosen: Int, onPick: (Int) -> Unit): LinearLayout {
            val row = LinearLayout(act).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, 0, 0, host.dp(8)) }
            }
            fun mark(on: Int) {
                for (i in names.indices) (row.getChildAt(i) as TextView).apply {
                    isSelected = i == on
                    setTextColor(if (i == on) Color.WHITE else UiTokens.color(ui.TEXT_SECONDARY))
                    background = UiTokens.rippleBg(
                        act,
                        if (i == on) UiTokens.BRAND_PRIMARY else ui.SURFACE_ELEVATED,
                        10,
                        strokeHex = if (i == on) null else ui.BORDER_SUBTLE,
                    )
                }
            }
            names.forEachIndexed { i, name ->
                row.addView(TextView(act).apply {
                    setText(name)
                    textSize = 13f
                    gravity = Gravity.CENTER
                    minimumHeight = host.dp(44)
                    setTypeface(null, Typeface.BOLD)
                    setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                        setMargins(if (i == 0) 0 else host.dp(6), 0, 0, 0)
                    }
                    setOnClickListener {
                        mark(i)
                        onPick(i)
                    }
                })
            }
            mark(chosen)
            return UiTokens.evenHeight(row)
        }

        // 2. Colours and language: the screens change at once
        container.addView(secHdr(act.getString(R.string.appearance)))
        val nightModes = listOf(
            AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM,
            AppCompatDelegate.MODE_NIGHT_NO,
            AppCompatDelegate.MODE_NIGHT_YES,
        )
        container.addView(
            choices(
                listOf(R.string.as_phone, R.string.light, R.string.dark),
                nightModes.indexOf(AppLook.nightMode(act)),
            ) { AppLook.setNightMode(act, nightModes[it]) }
        )
        container.addView(TextView(act).apply {
            val names = listOf(act.getString(R.string.as_phone)) + AppLook.LANGUAGES.map { it.second }
            val chosen = AppLook.language() + 1
            text = act.getString(R.string.language, names[chosen])
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            minimumHeight = host.dp(46)
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            setOnClickListener {
                MaterialAlertDialogBuilder(act)
                    .setTitle(act.getString(R.string.language_title))
                    .setSingleChoiceItems(names.toTypedArray(), chosen) { dialog, which ->
                        dialog.dismiss()
                        AppLook.setLanguage(which - 1)
                    }
                    .setNegativeButton(act.getString(R.string.cancel), null)
                    .show()
            }
        })

        // 3. How files open
        container.addView(secHdr(act.getString(R.string.reading)))
        val rPrefs = act.getSharedPreferences("zpdf_reader_prefs", Context.MODE_PRIVATE)
        val modes = listOf(
            OfflinePdfActivity.MODE_VERTICAL, OfflinePdfActivity.MODE_FLIP_LTR, OfflinePdfActivity.MODE_MANGA_RTL,
        )
        container.addView(
            choices(
                listOf(R.string.mode_scroll, R.string.mode_flip, R.string.mode_manga),
                modes.indexOf(rPrefs.getInt("reading_mode", OfflinePdfActivity.MODE_VERTICAL)),
            ) { rPrefs.edit().putInt("reading_mode", modes[it]).apply() }
        )
        val themes = listOf(
            OfflinePdfActivity.THEME_LIGHT, OfflinePdfActivity.THEME_SEPIA,
            OfflinePdfActivity.THEME_NIGHT, OfflinePdfActivity.THEME_AMOLED,
        )
        container.addView(
            choices(
                listOf(R.string.light, R.string.sepia, R.string.night, R.string.black),
                themes.indexOf(rPrefs.getInt("theme_mode", OfflinePdfActivity.THEME_LIGHT)),
            ) { rPrefs.edit().putInt("theme_mode", themes[it]).apply() }
        )

        // 4. The computer
        container.addView(secHdr(act.getString(R.string.computer)))
        val computer = host.savedServerUrl()?.let { CompanionSync.parseBaseAndToken(it).first }
        container.addView(TextView(act).apply {
            text = if (computer == null) act.getString(R.string.computer_none) else act.getString(R.string.computer_is, computer)
            textSize = 13f
            setTextColor(UiTokens.color(ui.ACCENT_BLUE))
            minimumHeight = host.dp(46)
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            setOnClickListener {
                sheet.dismiss()
                host.openServerUrlPrompt(null, null)
            }
        })

        // 5. Storage
        container.addView(secHdr(act.getString(R.string.storage)))
        val cacheMb = Formatter.formatShortFileSize(act, UpdateChecker.computeCacheBytes(act))
        val storageRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        storageRow.addView(TextView(act).apply {
            text = act.getString(R.string.cache_clear, cacheMb)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(8), 0)
            }
            setOnClickListener {
                UpdateChecker.clearAppCache(act)
                host.refreshLibrary()
                Toast.makeText(act, act.getString(R.string.cache_cleared), Toast.LENGTH_SHORT).show()
                sheet.dismiss()
            }
        })
        storageRow.addView(TextView(act).apply {
            text = act.getString(R.string.recents_clear)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.BRAND_SOFT))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                MaterialAlertDialogBuilder(act)
                    .setTitle(act.getString(R.string.recents_question))
                    .setMessage(act.getString(R.string.recents_note))
                    .setPositiveButton(act.getString(R.string.clear)) { _, _ ->
                        RecentDocsStore.clearAll(act)
                        host.refreshLibrary()
                        sheet.dismiss()
                    }
                    .setNegativeButton(act.getString(R.string.cancel), null)
                    .show()
            }
        })
        container.addView(UiTokens.evenHeight(storageRow))

        container.addView(TextView(act).apply {
            text = act.getString(R.string.privacy_note)
            textSize = 12f
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
            gravity = Gravity.CENTER
            setPadding(0, host.dp(16), 0, 0)
        })

        scroll.addView(container)
        sheet.setContentView(scroll)
        sheet.show()
        return sheet
    }
}
