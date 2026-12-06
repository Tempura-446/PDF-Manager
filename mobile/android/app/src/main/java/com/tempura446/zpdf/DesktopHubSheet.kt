// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import com.google.android.material.bottomsheet.BottomSheetDialog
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
        fun openServerUrlPrompt(prefillUrl: String? = null, prefillName: String? = null)
        fun probeAndConnect(url: String, userInitiated: Boolean = false)
        fun launchQrPairScanner()
        fun launchSendToDesktop()
        fun reopenDesktopHubSheet()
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
            text = "Desktop Companion Hub"
            textSize = 18.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(4))
        })
        val activePc = PairedComputersStore.getActive(act)
        val pairedPcs = PairedComputersStore.list(act)
        val currentUrl = activePc?.url ?: host.savedServerUrl()
        container.addView(TextView(act).apply {
            text = if (activePc != null) {
                "Active PC: ${activePc.name} (${activePc.displayHost}) · ${pairedPcs.size} paired"
            } else if (currentUrl != null) {
                "Paired: ${CompanionSync.parseBaseAndToken(currentUrl).first}"
            } else {
                "Scan QR code or auto-discover ZPDF Desktop on Wi-Fi. Pair unlimited computers."
            }
            textSize = 13f
            setTextColor(UiTokens.color(if (currentUrl != null) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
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
            text = "Scan QR Code"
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
            text = "+ Add PC URL"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(host.dp(4), 0, 0, 0)
            }
            setOnClickListener {
                sheet.dismiss()
                host.openServerUrlPrompt(prefillUrl = "", prefillName = null)
            }
        })
        container.addView(pairRow)

        // Multi-Computer Switcher List (unlimited paired PCs)
        if (pairedPcs.isNotEmpty()) {
            container.addView(TextView(act).apply {
                text = "PAIRED COMPUTERS (${pairedPcs.size}) · TAP TO SWITCH"
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(6))
            })
            for (pc in pairedPcs) {
                val isActive = activePc?.id == pc.id
                val row = LinearLayout(act).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(
                        act,
                        UiTokens.SURFACE_ELEVATED,
                        12,
                        if (isActive) UiTokens.ACCENT_GREEN else UiTokens.BORDER_SUBTLE,
                    )
                    setPadding(host.dp(12), host.dp(10), host.dp(10), host.dp(10))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { setMargins(0, host.dp(3), 0, host.dp(3)) }
                    setOnClickListener {
                        if (!isActive) {
                            PairedComputersStore.setActive(act, pc.id)
                            host.openHomeScreen("Switched active PC to ${pc.name}")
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
                    text = if (isActive) "${pc.name}  •  Active" else pc.name
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(if (isActive) UiTokens.ACCENT_GREEN else UiTokens.TEXT_PRIMARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                infoCol.addView(TextView(act).apply {
                    text = pc.displayHost
                    textSize = 12f
                    setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                val renameBtn = TextView(act).apply {
                    text = "Rename"
                    textSize = 11.5f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                    setPadding(host.dp(8), host.dp(6), host.dp(8), host.dp(6))
                    setOnClickListener {
                        val nameInput = EditText(act).apply {
                            setText(pc.name)
                            selectAll()
                        }
                        AlertDialog.Builder(act)
                            .setTitle("Rename Computer")
                            .setView(nameInput)
                            .setPositiveButton("Save") { _, _ ->
                                val n = nameInput.text.toString().trim()
                                if (n.isNotEmpty()) {
                                    PairedComputersStore.rename(act, pc.id, n)
                                    sheet.dismiss()
                                    host.reopenDesktopHubSheet()
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                }
                val forgetBtn = TextView(act).apply {
                    text = "Remove"
                    textSize = 11.5f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color("#EF4444"))
                    setPadding(host.dp(8), host.dp(6), host.dp(6), host.dp(6))
                    setOnClickListener {
                        PairedComputersStore.remove(act, pc.id)
                        host.openHomeScreen("Removed ${pc.name}")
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
            text = "Send File to PC"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.ACCENT_GREEN, 10)
            setPadding(host.dp(10), host.dp(10), host.dp(10), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(6), 0)
            }
            setOnClickListener {
                if (host.savedServerUrl() == null) {
                    Toast.makeText(act, "Pair a ZPDF Desktop PC first.", Toast.LENGTH_SHORT).show()
                } else {
                    sheet.dismiss()
                    host.launchSendToDesktop()
                }
            }
        })
        quickRow.addView(TextView(act).apply {
            text = "Web Companion"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = host.dp(44)
            background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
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
        container.addView(quickRow)

        if (currentUrl != null) {
            container.addView(TextView(act).apply {
                text = "Sync Progress, Favorites & Bookmarks with Desktop"
                textSize = 13f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
                gravity = Gravity.CENTER
                minimumHeight = host.dp(44)
                background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.ACCENT_GREEN)
                setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, 0, 0, host.dp(8)) }
                setOnClickListener {
                    Toast.makeText(act, "Syncing progress & bookmarks with Desktop…", Toast.LENGTH_SHORT).show()
                    if (!host.bgExecutor.isShutdown) {
                        host.bgExecutor.execute {
                            try {
                                val updated = CompanionSync.syncReadingProgress(act, currentUrl)
                                act.runOnUiThread {
                                    if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                    host.refreshLibrary()
                                    Toast.makeText(
                                        act,
                                        if (updated > 0) "Synced $updated book(s) from Desktop!" else "Progress & bookmarks are up to date!",
                                        Toast.LENGTH_SHORT,
                                    ).show()
                                }
                            } catch (e: Exception) {
                                act.runOnUiThread {
                                    if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                    Toast.makeText(act, "Sync failed: ${e.message}", Toast.LENGTH_LONG).show()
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
                        "Auto-Beam Phone Scans to Desktop: ON"
                    } else {
                        "Auto-Beam Phone Scans to Desktop: OFF"
                    }
                    setTextColor(UiTokens.color(if (beamOn) UiTokens.BRAND_SOFT else UiTokens.TEXT_SECONDARY))
                }
                syncBeamUi()
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                gravity = Gravity.CENTER
                minimumHeight = host.dp(42)
                background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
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
            text = "DISCOVERED ON LOCAL WI-FI"
            textSize = 11.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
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
            text = "Scanning local Wi-Fi for ZPDF Desktop…"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
        })
        container.addView(discoveredBox)

        // Section 2: Open Desktop Tabs & Bookshelf Library (Pull Offline)
        val openTabsBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        if (currentUrl != null) {
            container.addView(TextView(act).apply {
                text = "DESKTOP TABS & BOOKSHELF (TAP TO PULL OFFLINE)"
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(6))
            })
            openTabsBox.addView(TextView(act).apply {
                text = "Loading open tabs & Bookshelf from Desktop…"
                textSize = 13f
                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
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
                            text = "No ZPDF Desktop found on Wi-Fi. Enable LAN Companion in ZPDF Desktop, or tap Edit URL."
                            textSize = 12.5f
                            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                            background = UiTokens.shapeBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                        })
                    } else {
                        for (pc in found) {
                            val card = LinearLayout(act).apply {
                                orientation = LinearLayout.VERTICAL
                                background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 12, UiTokens.ACCENT_GREEN)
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
                                text = "${pc.name}  (v${pc.version.ifBlank { "LAN" }})"
                                textSize = 14.5f
                                setTypeface(null, Typeface.BOLD)
                                setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
                            })
                            card.addView(TextView(act).apply {
                                text = "${pc.baseUrl} · Tap to pair"
                                textSize = 12.5f
                                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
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
                                text = "Desktop unreachable (${err.message ?: "offline"})."
                                textSize = 12.5f
                                setTextColor(UiTokens.color(UiTokens.ACCENT_AMBER))
                                background = UiTokens.shapeBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                                setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                            })
                        }.onSuccess { files ->
                            if (files.isEmpty()) {
                                openTabsBox.addView(TextView(act).apply {
                                    text = "No open tabs on Desktop right now."
                                    textSize = 12.5f
                                    setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                                    setPadding(host.dp(4), host.dp(6), host.dp(4), host.dp(6))
                                })
                            } else {
                                for (f in files) {
                                    val sizeStr = if (f.sizeBytes > 0) String.format("%.1f MB", f.sizeBytes / (1024.0 * 1024.0)) else "PDF"
                                    val row = LinearLayout(act).apply {
                                        orientation = LinearLayout.HORIZONTAL
                                        gravity = Gravity.CENTER_VERTICAL
                                        background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
                                        setPadding(host.dp(14), host.dp(12), host.dp(14), host.dp(12))
                                        layoutParams = LinearLayout.LayoutParams(
                                            LinearLayout.LayoutParams.MATCH_PARENT,
                                            LinearLayout.LayoutParams.WRAP_CONTENT,
                                        ).apply { setMargins(0, host.dp(4), 0, host.dp(4)) }
                                        setOnClickListener {
                                            Toast.makeText(act, "Pulling ${f.name} for offline reading…", Toast.LENGTH_SHORT).show()
                                            sheet.dismiss()
                                            if (!host.bgExecutor.isShutdown) {
                                                host.bgExecutor.execute {
                                                    try {
                                                        val localUri = CompanionSync.pullDesktopFile(act, currentUrl, f)
                                                        act.runOnUiThread {
                                                            if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                                            Toast.makeText(act, "Saved ${f.name} offline!", Toast.LENGTH_SHORT).show()
                                                            OfflinePdfActivity.launch(act, localUri)
                                                        }
                                                    } catch (e: Exception) {
                                                        act.runOnUiThread {
                                                            if (act.isFinishing || act.isDestroyed) return@runOnUiThread
                                                            Toast.makeText(act, "Pull failed: ${e.message}", Toast.LENGTH_LONG).show()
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
                                        setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                                        maxLines = 1
                                        ellipsize = TextUtils.TruncateAt.END
                                    })
                                    col.addView(TextView(act).apply {
                                        text = "$sizeStr · Pull to phone"
                                        textSize = 12f
                                        setTextColor(UiTokens.color(UiTokens.ACCENT_BLUE))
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
