// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.text.SpannableString
import android.text.Spanned
import android.text.TextUtils
import android.text.style.BackgroundColorSpan
import android.text.style.ForegroundColorSpan
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import android.app.AlertDialog
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ExecutorService

/**
 * Callback interface bridging modal/bottom-sheet controllers in [ReaderSheets] with [OfflinePdfActivity].
 */
internal interface ReaderSheetsHost : ReaderAdapterHost {
    val currentDocUri: Uri?
    val currentPassword: String?
    val inkOverlay: InkOverlayView
    fun goToPage(targetIndex: Int)
    fun makeMiniPill(label: String, onClick: () -> Unit): TextView
    fun onLaunchOrganizeSave(ops: List<PageOrganizeOp>)
    fun onLaunchFormSave(values: Map<String, String>, flatten: Boolean)
}

/**
 * Navigation, search, OCR, thumbnail grid/organizer, form fill, signature library,
 * and text/sticky-note dialogs extracted from [OfflinePdfActivity].
 */
internal object ReaderSheets {

    fun promptTextStamp(host: ReaderSheetsHost, nx: Float, ny: Float) {
        val act = host.activity
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
        val input = EditText(act).apply {
            hint = "Type text, initials, or date…"
            setText(today)
            selectAll()
        }
        AlertDialog.Builder(act)
            .setTitle("Place Text / Date Stamp")
            .setMessage("Will be burned permanently as vector text into the PDF:")
            .setView(input)
            .setPositiveButton("Place") { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    host.inkOverlay.addTextStamp(nx, ny, txt)
                }
            }
            .setNeutralButton("Today ($today)") { _, _ ->
                host.inkOverlay.addTextStamp(nx, ny, today)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    fun promptStickyNote(host: ReaderSheetsHost, nx: Float, ny: Float) {
        val act = host.activity
        val input = EditText(act).apply {
            hint = "Enter sticky note comment…"
            minLines = 2
        }
        AlertDialog.Builder(act)
            .setTitle("Pin PDF Sticky Note")
            .setMessage("Saved as a standard PDF comment annotation (PDAnnotationText):")
            .setView(input)
            .setPositiveButton("Pin Note") { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    host.inkOverlay.addStickyNote(nx, ny, txt)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    fun showSignatureLibrarySheet(host: ReaderSheetsHost, onPick: (SavedSignature) -> Unit) {
        val act = host.activity
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(host.dp(20), host.dp(16), host.dp(20), host.dp(24))
        }
        container.addView(TextView(act).apply {
            text = "Saved Signatures"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(4))
        })
        container.addView(TextView(act).apply {
            text = "Draw your signature once and stamp it onto any PDF with one tap."
            textSize = 12.5f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(12))
        })

        val newBtn = TextView(act).apply {
            text = "+  Draw & Save New Signature"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(act, UiTokens.BRAND_PRIMARY, 10)
            setPadding(host.dp(14), host.dp(10), host.dp(14), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 0, 0, host.dp(12)) }
            setOnClickListener {
                sheet.dismiss()
                showDrawSignatureDialog(host) { created -> onPick(created) }
            }
        }
        container.addView(newBtn)

        val saved = SignatureStore.list(act)
        if (saved.isEmpty()) {
            container.addView(TextView(act).apply {
                text = "No saved signatures yet. Tap above to draw and save your first signature."
                textSize = 13f
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(8))
            })
        } else {
            for (sig in saved) {
                val row = LinearLayout(act).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(act, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
                    setPadding(host.dp(14), host.dp(12), host.dp(10), host.dp(12))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { setMargins(0, host.dp(4), 0, host.dp(4)) }
                    setOnClickListener {
                        sheet.dismiss()
                        onPick(sig)
                    }
                }
                row.addView(TextView(act).apply {
                    text = "${sig.name}  (${sig.strokes.size} strokes)"
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                })
                row.addView(host.makeMiniPill("Delete") {
                    SignatureStore.delete(act, sig.id)
                    sheet.dismiss()
                    showSignatureLibrarySheet(host, onPick)
                })
                container.addView(row)
            }
        }

        sheet.setContentView(container)
        sheet.show()
    }

    private fun showDrawSignatureDialog(host: ReaderSheetsHost, onSaved: (SavedSignature) -> Unit) {
        val act = host.activity
        val box = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(host.dp(16), host.dp(12), host.dp(16), host.dp(8))
        }
        val nameInput = EditText(act).apply {
            hint = "Signature label (e.g. Full Name, Initials)"
            setText("My Signature")
        }
        val pad = InkOverlayView(act).apply {
            setBackgroundColor(Color.WHITE)
            activeColor = Color.parseColor("#111827")
            activeHighlighter = false
            textStampMode = false
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                host.dp(180),
            ).apply { setMargins(0, host.dp(10), 0, host.dp(6)) }
        }
        box.addView(nameInput)
        box.addView(pad)

        AlertDialog.Builder(act)
            .setTitle("Draw Signature")
            .setMessage("Sign with your finger or stylus inside the white box:")
            .setView(box)
            .setPositiveButton("Save & Stamp") { _, _ ->
                val raw = pad.getAllStrokes()[0]?.map { it.points } ?: emptyList()
                val sig = SignatureStore.save(act, nameInput.text.toString(), raw)
                if (sig != null) {
                    onSaved(sig)
                } else {
                    Toast.makeText(act, "Draw your signature first.", Toast.LENGTH_SHORT).show()
                }
            }
            .setNeutralButton("Cancel", null)
            .show()
    }

    fun showFormFillSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val srcUri = host.currentDocUri ?: return
        val pw = host.currentPassword
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(host.dp(18), host.dp(14), host.dp(18), host.dp(22))
        }
        container.addView(TextView(act).apply {
            text = "Fill PDF Form (100% Offline)"
            textSize = 17.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(8))
        })
        val statusLbl = TextView(act).apply {
            text = "Inspecting AcroForm fields…"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(10))
        }
        container.addView(statusLbl)

        val fieldsBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(act).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.50f).toInt(),
            )
            addView(fieldsBox)
        }
        container.addView(scroll)

        val flattenBox = CheckBox(act).apply {
            text = "Flatten form fields (lock permanently into PDF)"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 13f
            setPadding(0, host.dp(8), 0, host.dp(8))
            visibility = View.GONE
        }
        container.addView(flattenBox)

        val saveBtn = TextView(act).apply {
            text = "Save Filled PDF"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(48)
            background = UiTokens.rippleBg(act, UiTokens.BRAND_PRIMARY, 12)
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, host.dp(8), 0, 0) }
        }
        container.addView(saveBtn)

        sheet.setContentView(container)
        sheet.show()

        if (host.renderExecutor.isShutdown) return
        host.renderExecutor.execute {
            val fields = try {
                MobilePdfTools.inspectFormFields(act, srcUri, pw)
            } catch (_: Exception) {
                emptyList()
            }
            act.runOnUiThread {
                if (act.isFinishing || act.isDestroyed || !sheet.isShowing) return@runOnUiThread
                if (fields.isEmpty()) {
                    statusLbl.text = "No interactive AcroForm fields found in this PDF. Tip: Use Fill & Sign → Text / Date to type on flat/scanned forms!"
                    return@runOnUiThread
                }
                statusLbl.text = "Found ${fields.size} interactive field(s):"
                flattenBox.visibility = View.VISIBLE
                saveBtn.visibility = View.VISIBLE
                val getters = LinkedHashMap<String, () -> String>()

                for (f in fields) {
                    if (f.fieldType == "checkbox") {
                        val cb = CheckBox(act).apply {
                            text = f.label
                            isChecked = f.value == "true"
                            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                            textSize = 14f
                            setPadding(host.dp(4), host.dp(8), host.dp(4), host.dp(8))
                        }
                        fieldsBox.addView(cb)
                        getters[f.fullyQualifiedName] = { if (cb.isChecked) "true" else "false" }
                    } else if ((f.fieldType == "choice" || f.fieldType == "radio") && f.options.isNotEmpty()) {
                        fieldsBox.addView(TextView(act).apply {
                            text = f.label
                            textSize = 12.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                            setPadding(0, host.dp(8), 0, host.dp(4))
                        })
                        val items = ArrayList<String>(f.options.size + 1).apply {
                            add("")
                            addAll(f.options)
                            // (A combo box can hold something that isn't one of its choices.)
                            if (f.fieldType == "choice" && f.value.isNotBlank() && none { it.equals(f.value, ignoreCase = true) }) add(f.value)
                        }
                        val adapter = ArrayAdapter(act, android.R.layout.simple_spinner_item, items).apply {
                            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
                        }
                        val sp = Spinner(act).apply {
                            this.adapter = adapter
                            background = UiTokens.shapeBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                            setPadding(host.dp(10), host.dp(6), host.dp(10), host.dp(6))
                            val idx = items.indexOf(f.value).takeIf { it >= 0 }
                                ?: items.indexOfFirst { it.equals(f.value, ignoreCase = true) }
                            if (idx >= 0) setSelection(idx)
                        }
                        fieldsBox.addView(sp)
                        getters[f.fullyQualifiedName] = { sp.selectedItem?.toString() ?: "" }
                    } else {
                        fieldsBox.addView(TextView(act).apply {
                            text = if (f.options.isNotEmpty()) "${f.label} (${f.options.joinToString(", ")})" else f.label
                            textSize = 12.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                            setPadding(0, host.dp(8), 0, host.dp(4))
                        })
                        val isMultiline = f.fieldType == "multiline"
                        val ed = EditText(act).apply {
                            setText(f.value)
                            hint = f.label
                            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                            setHintTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                            textSize = 14f
                            background = UiTokens.shapeBg(act, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                            if (isMultiline) {
                                isSingleLine = false
                                minLines = 3
                                maxLines = 6
                                gravity = Gravity.TOP or Gravity.START
                            } else {
                                isSingleLine = true
                                imeOptions = EditorInfo.IME_ACTION_NEXT
                            }
                        }
                        fieldsBox.addView(ed)
                        getters[f.fullyQualifiedName] = { ed.text.toString() }
                    }
                }

                saveBtn.setOnClickListener {
                    val map = LinkedHashMap<String, String>()
                    for ((k, fn) in getters) map[k] = fn()
                    sheet.dismiss()
                    host.onLaunchFormSave(map, flattenBox.isChecked)
                }
            }
        }
    }

    fun showSearchSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val doc = synchronized(host.docLock) { host.document } ?: return
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        container.addView(TextView(act).apply {
            text = "Search Document"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, host.dp(10))
        })

        val bar = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 0, 0, host.dp(10)) }
        }
        val input = EditText(act).apply {
            hint = "Find words or phrases…"
            setHintTextColor(Color.parseColor("#6B7280"))
            setTextColor(Color.WHITE)
            textSize = 14f
            isSingleLine = true
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            background = host.pillBg("#0E1117", host.dp(10).toFloat(), strokeColor = "#2E3646")
            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(8), 0)
            }
        }
        val goBtn = TextView(act).apply {
            text = "Search"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = host.pillBg("#EA4335", host.dp(10).toFloat())
            setPadding(host.dp(14), host.dp(11), host.dp(14), host.dp(11))
        }
        bar.addView(input)
        bar.addView(goBtn)
        container.addView(bar)

        val statusView = TextView(act).apply {
            text = "100% offline full-text search"
            textSize = 12.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            setPadding(0, 0, 0, host.dp(8))
        }
        container.addView(statusView)

        val resultsList = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(act).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.45f).toInt(),
            )
            addView(resultsList)
        }
        container.addView(scroll)

        var searchGen = 0
        fun runSearch() {
            val q = input.text.toString().trim()
            if (q.isEmpty() || act.isFinishing || act.isDestroyed || host.renderExecutor.isShutdown) return
            val myGen = ++searchGen
            statusView.text = "Searching ${host.pageCount} pages…"
            resultsList.removeAllViews()
            host.renderExecutor.execute {
                val hits = try {
                    doc.searchText(q, maxHits = 80)
                } catch (_: Exception) {
                    emptyList()
                }
                act.runOnUiThread {
                    if (act.isFinishing || act.isDestroyed || !sheet.isShowing || myGen != searchGen) return@runOnUiThread
                    val totalMatches = hits.sumOf { it.matchCount }
                    statusView.text = if (hits.isEmpty()) {
                        "No matches found for \"$q\"."
                    } else {
                        "$totalMatches match(es) across ${hits.size} page(s)"
                    }
                    resultsList.removeAllViews()
                    for (hit in hits) {
                        val card = LinearLayout(act).apply {
                            orientation = LinearLayout.VERTICAL
                            background = host.pillBg("#1E2532", host.dp(10).toFloat(), strokeColor = "#2B3344")
                            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
                            layoutParams = LinearLayout.LayoutParams(
                                LinearLayout.LayoutParams.MATCH_PARENT,
                                LinearLayout.LayoutParams.WRAP_CONTENT,
                            ).apply { setMargins(0, host.dp(4), 0, host.dp(4)) }
                            setOnClickListener {
                                sheet.dismiss()
                                host.goToPage(hit.pageIndex)
                            }
                        }
                        card.addView(TextView(act).apply {
                            text = "Page ${hit.pageIndex + 1}  ·  ${hit.matchCount} match${if (hit.matchCount == 1) "" else "es"}"
                            textSize = 12f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(Color.parseColor("#F87171"))
                        })
                        val span = SpannableString(hit.snippet)
                        val lower = hit.snippet.lowercase()
                        val ql = q.lowercase()
                        if (ql.isNotEmpty()) {
                            var p = lower.indexOf(ql)
                            while (p >= 0) {
                                val start = p.coerceIn(0, span.length)
                                val end = (p + ql.length).coerceIn(start, span.length)
                                if (end > start) {
                                    span.setSpan(
                                        BackgroundColorSpan(Color.parseColor("#854D0E")),
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
                                    )
                                    span.setSpan(
                                        ForegroundColorSpan(Color.WHITE),
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
                                    )
                                }
                                p = lower.indexOf(ql, p + ql.length)
                            }
                        }
                        card.addView(TextView(act).apply {
                            text = span
                            textSize = 13f
                            setTextColor(Color.parseColor("#E5E7EB"))
                            setPadding(0, host.dp(4), 0, 0)
                        })
                        resultsList.addView(card)
                    }
                }
            }
        }

        goBtn.setOnClickListener { runSearch() }
        input.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEARCH) {
                runSearch()
                true
            } else false
        }

        sheet.setContentView(container)
        sheet.show()
    }

    fun showTocSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val doc = synchronized(host.docLock) { host.document } ?: return
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        container.addView(TextView(act).apply {
            text = "Table of Contents"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, host.dp(10))
        })
        val listBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        val loading = TextView(act).apply {
            text = "Loading outline…"
            textSize = 13.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            setPadding(0, host.dp(8), 0, host.dp(8))
        }
        listBox.addView(loading)
        val scroll = ScrollView(act).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.52f).toInt(),
            )
            addView(listBox)
        }
        container.addView(scroll)
        sheet.setContentView(container)
        sheet.show()

        if (host.renderExecutor.isShutdown) return
        host.renderExecutor.execute {
            val entries = try {
                doc.getTableOfContents()
            } catch (_: Exception) {
                emptyList()
            }
            act.runOnUiThread {
                if (act.isFinishing || act.isDestroyed || !sheet.isShowing) return@runOnUiThread
                listBox.removeAllViews()
                if (entries.isEmpty()) {
                    listBox.addView(TextView(act).apply {
                        text = "This document has no embedded Table of Contents. Use Pages or Search to navigate."
                        textSize = 13.5f
                        setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                        setPadding(0, host.dp(10), 0, host.dp(10))
                    })
                    return@runOnUiThread
                }
                for (entry in entries) {
                    val row = LinearLayout(act).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        background = host.pillBg("#1E2532", host.dp(10).toFloat())
                        setPadding(host.dp(12 + entry.level * 14), host.dp(10), host.dp(12), host.dp(10))
                        layoutParams = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT,
                        ).apply { setMargins(0, host.dp(3), 0, host.dp(3)) }
                        setOnClickListener {
                            sheet.dismiss()
                            host.goToPage(entry.pageIndex)
                        }
                    }
                    row.addView(TextView(act).apply {
                        text = entry.title
                        textSize = if (entry.level == 0) 14f else 13f
                        setTypeface(null, if (entry.level == 0) Typeface.BOLD else Typeface.NORMAL)
                        setTextColor(if (entry.level == 0) Color.WHITE else Color.parseColor("#CBD5E1"))
                        maxLines = 2
                        ellipsize = TextUtils.TruncateAt.END
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    row.addView(TextView(act).apply {
                        text = "p.${entry.pageIndex + 1}"
                        textSize = 12f
                        setTextColor(Color.parseColor("#F87171"))
                        setPadding(host.dp(8), 0, 0, 0)
                    })
                    listBox.addView(row)
                }
            }
        }
    }

    fun showPageTextSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val doc = synchronized(host.docLock) { host.document } ?: return
        val curPage = host.pageIndex
        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        val hdr = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, host.dp(10))
        }
        hdr.addView(TextView(act).apply {
            text = "Page ${curPage + 1} Text"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        var extracted = ""
        val copyBtn = host.makeMiniPill("Copy All") {
            if (extracted.isNotBlank()) {
                val cm = act.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("ZPDF Page ${curPage + 1}", extracted))
                Toast.makeText(act, "Copied page ${curPage + 1} text", Toast.LENGTH_SHORT).show()
            }
        }
        val shareBtn = host.makeMiniPill("Share") {
            if (extracted.isNotBlank()) {
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, extracted)
                }
                act.startActivity(Intent.createChooser(send, "Share Page Text"))
            }
        }
        hdr.addView(copyBtn)
        hdr.addView(shareBtn)
        container.addView(hdr)

        val textView = TextView(act).apply {
            text = "Extracting text…"
            textSize = 14f
            setTextColor(Color.parseColor("#E5E7EB"))
            setTextIsSelectable(true)
            setLineSpacing(4f, 1.25f)
            setPadding(host.dp(12), host.dp(12), host.dp(12), host.dp(12))
            background = host.pillBg("#0E1117", host.dp(12).toFloat(), strokeColor = "#262D3A")
        }
        val scroll = ScrollView(act).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.52f).toInt(),
            )
            addView(textView)
        }
        container.addView(scroll)
        sheet.setContentView(container)
        sheet.show()

        if (host.renderExecutor.isShutdown) return
        host.renderExecutor.execute {
            var txt = try {
                doc.extractPageText(curPage)
            } catch (_: Exception) {
                ""
            }
            var usedOcr = false
            if (txt.isBlank()) {
                act.runOnUiThread {
                    if (sheet.isShowing) {
                        textView.text = "No embedded text — running on-device OCR (100% offline)…"
                    }
                }
                try {
                    val bmp = synchronized(host.docLock) {
                        doc.renderPage(curPage, 1600, false, 0)
                    }
                    if (bmp != null) {
                        try {
                            txt = OfflineOcrEngine.recognizeBitmap(bmp).fullText
                            if (txt.isNotBlank()) usedOcr = true
                        } finally {
                            bmp.recycle()
                        }
                    }
                } catch (_: Exception) {
                }
            }
            act.runOnUiThread {
                if (act.isFinishing || act.isDestroyed || !sheet.isShowing) return@runOnUiThread
                extracted = txt
                textView.text = when {
                    txt.isNotBlank() && usedOcr -> "[On-Device OCR]\n\n$txt"
                    txt.isNotBlank() -> txt
                    else -> "(No text detected on this page.)"
                }
            }
        }
    }

    fun showThumbnailGridSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val total = host.pageCount
        if (total <= 0) return
        val isPdf = synchronized(host.docLock) { host.document?.formatBadge == "PDF" }
        val ops = MutableList(total) { PageOrganizeOp(it, 0) }
        var organizeMode = false

        val sheet = BottomSheetDialog(act)
        val container = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(host.dp(12), host.dp(14), host.dp(12), host.dp(16))
        }
        val hdr = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(host.dp(6), 0, host.dp(6), host.dp(10))
        }
        val titleLbl = TextView(act).apply {
            text = "All Pages ($total)"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 16f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        lateinit var gridAdapter: ThumbnailGridAdapter
        lateinit var organizeBtn: TextView
        lateinit var saveOrgBtn: TextView

        saveOrgBtn = TextView(act).apply {
            text = "Save PDF"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(40)
            visibility = View.GONE
            background = UiTokens.rippleBg(act, UiTokens.BRAND_PRIMARY, 10)
            setPadding(host.dp(12), host.dp(8), host.dp(12), host.dp(8))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(host.dp(6), 0, 0, 0) }
            setOnClickListener {
                sheet.dismiss()
                host.onLaunchOrganizeSave(ops.toList())
            }
        }

        organizeBtn = host.makeMiniPill("Organize") {
            organizeMode = !organizeMode
            organizeBtn.text = if (organizeMode) "Cancel" else "Organize"
            saveOrgBtn.visibility = if (organizeMode) View.VISIBLE else View.GONE
            titleLbl.text = if (organizeMode) "Tap a page to edit (${ops.size})" else "All Pages ($total)"
            if (!organizeMode) {
                ops.clear()
                for (i in 0 until total) ops.add(PageOrganizeOp(i, 0))
            }
            gridAdapter.notifyDataSetChanged()
        }.apply {
            visibility = if (isPdf) View.VISIBLE else View.GONE
        }

        hdr.addView(titleLbl)
        hdr.addView(organizeBtn)
        hdr.addView(saveOrgBtn)
        container.addView(hdr)

        gridAdapter = ThumbnailGridAdapter(host, ops, isOrganizeMode = { organizeMode }) { pos ->
            if (!organizeMode) {
                sheet.dismiss()
                host.goToPage(ops[pos].sourcePageIndex)
            } else {
                val item = ops[pos]
                val actions = mutableListOf("Rotate 90° CW")
                if (pos > 0) actions.add("Move Left")
                if (pos < ops.size - 1) actions.add("Move Right")
                if (ops.size > 1) actions.add("Delete Page")
                AlertDialog.Builder(act)
                    .setTitle("Page ${pos + 1} (Orig p.${item.sourcePageIndex + 1})")
                    .setItems(actions.toTypedArray()) { _, which ->
                        when (actions[which]) {
                            "Rotate 90° CW" -> ops[pos] = item.copy(extraRotationDeg = (item.extraRotationDeg + 90) % 360)
                            "Move Left" -> {
                                val prev = ops[pos - 1]
                                ops[pos - 1] = item
                                ops[pos] = prev
                            }
                            "Move Right" -> {
                                val next = ops[pos + 1]
                                ops[pos + 1] = item
                                ops[pos] = next
                            }
                            "Delete Page" -> ops.removeAt(pos)
                        }
                        titleLbl.text = "Tap a page to edit (${ops.size})"
                        gridAdapter.notifyDataSetChanged()
                    }
                    .show()
            }
        }

        val grid = RecyclerView(act).apply {
            layoutManager = GridLayoutManager(act, 3)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.62f).toInt(),
            )
            adapter = gridAdapter
            scrollToPosition(host.pageIndex)
        }
        container.addView(grid)
        sheet.setContentView(container)
        sheet.show()
    }
}
