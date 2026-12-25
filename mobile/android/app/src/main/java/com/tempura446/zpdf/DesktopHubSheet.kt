// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.text.format.Formatter
import android.net.Uri
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import java.util.concurrent.ExecutorService

/**
 * Desktop Companion Hub bottom sheet: QR pairing, multi-PC switching, UDP Wi-Fi discovery,
 * two-way progress/favorite sync, and one-tap file pull from live Desktop tabs/Bookshelf.
 */
internal object DesktopHubSheet {

    interface Host {
        val activity: Activity
        val bgExecutor: ExecutorService
        fun dp(v: Int): Int
        fun savedServerUrl(): String?
        fun openHomeScreen(statusMsg: String?)
        fun refreshLibrary()
        fun openServerUrlPrompt(prefillUrl: String?, prefillName: String?)
        fun probeAndConnect(url: String, userInitiated: Boolean = false)
        fun launchQrPairScanner()
        fun launchSendToDesktop()
        fun reopenDesktopHubSheet()
    }

    fun show(host: Host) {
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
            text = act.getString(R.string.hub_title)
            textSize = 18.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(4))
        })
        val activePc = PairedComputersStore.getActive(act)
        val pairedPcs = PairedComputersStore.list(act)
        val currentUrl = activePc?.url ?: host.savedServerUrl()
        container.addView(TextView(act).apply {
            text = if (activePc != null) {
                act.getString(R.string.hub_with, activePc.name, activePc.displayHost)
            } else if (currentUrl != null) {
                act.getString(R.string.hub_with_address, CompanionSync.parseBaseAndToken(currentUrl).first)
            } else {
                act.getString(R.string.hub_intro)
            }
            textSize = 13f
            setTextColor(UiTokens.color(if (currentUrl != null) ui.ACCENT_GREEN else ui.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(12))
        })

        // Primary Pairing Row: Scan QR Code + Add PC Manually
        val pairRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 0, 0, host.dp(10)) }
        }
        pairRow.addView(TextView(act).apply {
            text = act.getString(R.string.scan_code)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, UiTokens.BRAND_PRIMARY, 10)
            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.3f).apply {
                setMargins(0, 0, host.dp(6), 0)
            }
            setOnClickListener {
                sheet.dismiss()
                host.launchQrPairScanner()
            }
        })
        pairRow.addView(TextView(act).apply {
            text = act.getString(R.string.enter_address)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(host.dp(4), 0, 0, 0)
            }
            setOnClickListener {
                sheet.dismiss()
                host.openServerUrlPrompt(prefillUrl = "", prefillName = null)
            }
        })
        container.addView(UiTokens.evenHeight(pairRow))

        // Multi-Computer Switcher List (unlimited paired PCs)
        if (pairedPcs.isNotEmpty()) {
            container.addView(TextView(act).apply {
                text = act.getString(R.string.hub_computers, pairedPcs.size)
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(ui.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(6))
            })
            for (pc in pairedPcs) {
                val isActive = activePc?.id == pc.id
                val row = LinearLayout(act).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(
                        act,
                        ui.SURFACE_ELEVATED,
                        12,
                        if (isActive) ui.ACCENT_GREEN else ui.BORDER_SUBTLE,
                    )
                    setPadding(host.dp(12), host.dp(10), host.dp(10), host.dp(10))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { setMargins(0, host.dp(3), 0, host.dp(3)) }
                    setOnClickListener {
                        if (!isActive) {
                            PairedComputersStore.setActive(act, pc.id)
                            host.openHomeScreen(act.getString(R.string.hub_switched, pc.name))
                            sheet.dismiss()
                            host.reopenDesktopHubSheet()
                        }
                    }
                }
                val infoCol = LinearLayout(act).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                infoCol.addView(TextView(act).apply {
                    text = if (isActive) act.getString(R.string.hub_in_use, pc.name) else pc.name
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(if (isActive) ui.ACCENT_GREEN else ui.TEXT_PRIMARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                infoCol.addView(TextView(act).apply {
                    text = pc.displayHost
                    textSize = 12f
                    setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                val renameBtn = TextView(act).apply {
                    text = act.getString(R.string.rename)
                    textSize = 12.5f
                    gravity = Gravity.CENTER
                    minimumHeight = host.dp(44)
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                    setPadding(host.dp(8), host.dp(6), host.dp(8), host.dp(6))
                    setOnClickListener {
                        val nameInput = EditText(act).apply {
                            setText(pc.name)
                            selectAll()
                        }
                        MaterialAlertDialogBuilder(act)
                            .setTitle(act.getString(R.string.rename_title))
                            .setView(UiTokens.inQuestion(nameInput))
                            .setPositiveButton(act.getString(R.string.save)) { _, _ ->
                                val n = nameInput.text.toString().trim()
                                if (n.isNotEmpty()) {
                                    PairedComputersStore.rename(act, pc.id, n)
                                    sheet.dismiss()
                                    host.reopenDesktopHubSheet()
                                }
                            }
                            .setNegativeButton(act.getString(R.string.cancel), null)
                            .show()
                    }
                }
                val forgetBtn = TextView(act).apply {
                    text = act.getString(R.string.remove)
                    textSize = 12.5f
                    gravity = Gravity.CENTER
                    minimumHeight = host.dp(44)
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(ui.BRAND_SOFT))
                    setPadding(host.dp(8), host.dp(6), host.dp(6), host.dp(6))
                    setOnClickListener {
                        PairedComputersStore.remove(act, pc.id)
                        host.openHomeScreen(act.getString(R.string.hub_removed, pc.name))
                        sheet.dismiss()
                        host.reopenDesktopHubSheet()
                    }
                }
                row.addView(infoCol)
                row.addView(renameBtn)
                row.addView(forgetBtn)
                container.addView(row)
            }
        }

        // Action row: Beam Local File + Open Web Companion
        val quickRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, host.dp(10), 0, host.dp(10)) }
        }
        quickRow.addView(TextView(act).apply {
            text = act.getString(R.string.send_file)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.FILL_GREEN, 10)
            setPadding(host.dp(10), host.dp(10), host.dp(10), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(6), 0)
            }
            setOnClickListener {
                if (host.savedServerUrl() == null) {
                    Toast.makeText(act, act.getString(R.string.connect_first), Toast.LENGTH_SHORT).show()
                } else {
                    sheet.dismiss()
                    host.launchSendToDesktop()
                }
            }
        })
        quickRow.addView(TextView(act).apply {
            text = act.getString(R.string.hub_page)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
            setPadding(host.dp(10), host.dp(10), host.dp(10), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(host.dp(4), 0, 0, 0)
            }
            setOnClickListener {
                sheet.dismiss()
                val u = host.savedServerUrl()
                if (u.isNullOrBlank()) host.openServerUrlPrompt(null, null) else host.probeAndConnect(u, true)
            }
        })
        container.addView(UiTokens.evenHeight(quickRow))

        if (currentUrl != null) {
            container.addView(TextView(act).apply {
                text = act.getString(R.string.sync)
                textSize = 13f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(ui.ACCENT_GREEN))
                gravity = Gravity.CENTER
                minimumHeight = host.dp(44)
                background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.ACCENT_GREEN)
                setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, 0, 0, host.dp(8)) }
                setOnClickListener {
                    Toast.makeText(act, act.getString(R.string.syncing), Toast.LENGTH_SHORT).show()
                    if (!host.bgExecutor.isShutdown) {
                        host.bgExecutor.execute {
                            try {
                                val updated = CompanionSync.syncReadingProgress(act, currentUrl)
                                act.runOnUiThread {
                                    if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                    host.refreshLibrary()
                                    Toast.makeText(
                                        act,
                                        if (updated > 0) act.resources.getQuantityString(R.plurals.synced, updated, updated) else act.getString(R.string.synced_same),
                                        Toast.LENGTH_SHORT,
                                    ).show()
                                }
                            } catch (e: Exception) {
                                act.runOnUiThread {
                                    if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                    Toast.makeText(act, act.getString(R.string.sync_failed, e.said(act)), Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                }
            })

            container.addView(TextView(act).apply {
                var beamOn = CompanionSync.isAutoBeamScansEnabled(act)
                fun syncBeamUi() {
                    text = if (beamOn) {
                        act.getString(R.string.autosend_on)
                    } else {
                        act.getString(R.string.autosend_off)
                    }
                    setTextColor(UiTokens.color(if (beamOn) ui.BRAND_SOFT else ui.TEXT_SECONDARY))
                }
                syncBeamUi()
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                gravity = Gravity.CENTER
                minimumHeight = host.dp(42)
                background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
                setPadding(host.dp(12), host.dp(8), host.dp(12), host.dp(8))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, 0, 0, host.dp(12)) }
                setOnClickListener {
                    beamOn = !beamOn
                    CompanionSync.setAutoBeamScansEnabled(act, beamOn)
                    syncBeamUi()
                }
            })
        }

        // Section 1: Auto-Find Desktop on Wi-Fi (UDP Discovery)
        container.addView(TextView(act).apply {
            text = act.getString(R.string.hub_found)
            textSize = 11.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
            setPadding(0, host.dp(4), 0, host.dp(6))
        })
        val discoveredBox = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 0, 0, host.dp(12)) }
        }
        discoveredBox.addView(TextView(act).apply {
            text = act.getString(R.string.hub_searching)
            textSize = 13f
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
        })
        container.addView(discoveredBox)

        // Section 2: Open Desktop Tabs & Bookshelf Library (Pull Offline)
        val openTabsBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        if (currentUrl != null) {
            container.addView(TextView(act).apply {
                text = act.getString(R.string.hub_files)
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(ui.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(6))
            })
            openTabsBox.addView(TextView(act).apply {
                text = act.getString(R.string.loading)
                textSize = 13f
                setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
            })
            container.addView(openTabsBox)
        }

        scroll.addView(container)
        sheet.setContentView(scroll)
        sheet.show()

        if (!host.bgExecutor.isShutdown) {
            host.bgExecutor.execute {
                val found = CompanionSync.discoverDesktops(timeoutMs = 750)
                act.runOnUiThread {
                    if (act.isFinishing || act.isDestroyed || !sheet.isShowing) return@runOnUiThread
                    discoveredBox.removeAllViews()
                    if (found.isEmpty()) {
                        discoveredBox.addView(TextView(act).apply {
                            text = act.getString(R.string.hub_none)
                            textSize = 12.5f
                            setTextColor(UiTokens.color(ui.TEXT_MUTED))
                            background = UiTokens.shapeBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
                            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                        })
                    } else {
                        for (pc in found) {
                            val card = LinearLayout(act).apply {
                                orientation = LinearLayout.VERTICAL
                                background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 12, ui.ACCENT_GREEN)
                                setPadding(host.dp(14), host.dp(12), host.dp(14), host.dp(12))
                                layoutParams = LinearLayout.LayoutParams(
                                    LinearLayout.LayoutParams.MATCH_PARENT,
                                    LinearLayout.LayoutParams.WRAP_CONTENT,
                                ).apply { setMargins(0, host.dp(4), 0, host.dp(4)) }
                                setOnClickListener {
                                    sheet.dismiss()
                                    host.openServerUrlPrompt(prefillUrl = pc.baseUrl, prefillName = pc.name)
                                }
                            }
                            card.addView(TextView(act).apply {
                                text = if (pc.version.isBlank()) pc.name else "${pc.name}  ·  ZPDF ${pc.version}"
                                textSize = 14.5f
                                setTypeface(null, Typeface.BOLD)
                                setTextColor(UiTokens.color(ui.ACCENT_GREEN))
                            })
                            card.addView(TextView(act).apply {
                                text = act.getString(R.string.hub_tap_connect, pc.baseUrl)
                                textSize = 12.5f
                                setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                                setPadding(0, host.dp(2), 0, 0)
                            })
                            discoveredBox.addView(card)
                        }
                    }
                }
            }

            if (currentUrl != null) {
                host.bgExecutor.execute {
                    val filesResult = try {
                        Result.success(CompanionSync.fetchDesktopFiles(currentUrl))
                    } catch (e: Exception) {
                        Result.failure(e)
                    }
                    act.runOnUiThread {
                        if (act.isFinishing || act.isDestroyed || !sheet.isShowing) return@runOnUiThread
                        openTabsBox.removeAllViews()
                        filesResult.onFailure { err ->
                            openTabsBox.addView(TextView(act).apply {
                                text = act.getString(R.string.hub_unreachable, err.said(act))
                                textSize = 12.5f
                                setTextColor(UiTokens.color(ui.ACCENT_AMBER))
                                background = UiTokens.shapeBg(act, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
                                setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                            })
                        }.onSuccess { files ->
                            if (files.isEmpty()) {
                                openTabsBox.addView(TextView(act).apply {
                                    text = act.getString(R.string.hub_nothing_open)
                                    textSize = 12.5f
                                    setTextColor(UiTokens.color(ui.TEXT_MUTED))
                                    setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
                                })
                            } else {
                                for (f in files) {
                                    val sizeStr = if (f.sizeBytes > 0) Formatter.formatShortFileSize(act, f.sizeBytes) else "PDF"
                                    val row = LinearLayout(act).apply {
                                        orientation = LinearLayout.HORIZONTAL
                                        gravity = Gravity.CENTER_VERTICAL
                                        background = UiTokens.rippleBg(act, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
                                        setPadding(host.dp(14), host.dp(12), host.dp(14), host.dp(12))
                                        layoutParams = LinearLayout.LayoutParams(
                                            LinearLayout.LayoutParams.MATCH_PARENT,
                                            LinearLayout.LayoutParams.WRAP_CONTENT,
                                        ).apply { setMargins(0, host.dp(4), 0, host.dp(4)) }
                                        setOnClickListener {
                                            Toast.makeText(act, act.getString(R.string.hub_getting, f.name), Toast.LENGTH_SHORT).show()
                                            sheet.dismiss()
                                            if (!host.bgExecutor.isShutdown) {
                                                host.bgExecutor.execute {
                                                    try {
                                                        val localUri = CompanionSync.pullDesktopFile(act, currentUrl, f)
                                                        act.runOnUiThread {
                                                            if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                                            Toast.makeText(act, act.getString(R.string.hub_got, f.name), Toast.LENGTH_SHORT).show()
                                                            OfflinePdfActivity.launch(act, localUri)
                                                        }
                                                    } catch (e: Exception) {
                                                        act.runOnUiThread {
                                                            if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                                            Toast.makeText(act, act.getString(R.string.hub_get_failed, e.said(act)), Toast.LENGTH_LONG).show()
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    val col = LinearLayout(act).apply {
                                        orientation = LinearLayout.VERTICAL
                                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                                    }
                                    col.addView(TextView(act).apply {
                                        text = f.name
                                        textSize = 14f
                                        setTypeface(null, Typeface.BOLD)
                                        setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
                                        maxLines = 1
                                        ellipsize = TextUtils.TruncateAt.END
                                    })
                                    col.addView(TextView(act).apply {
                                        text = act.getString(R.string.hub_get, sizeStr)
                                        textSize = 12f
                                        setTextColor(UiTokens.color(ui.ACCENT_BLUE))
                                    })
                                    row.addView(col)
                                    openTabsBox.addView(row)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
