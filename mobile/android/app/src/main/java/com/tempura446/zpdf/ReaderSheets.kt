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
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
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
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
        val input = EditText(skin).apply {
            hint = act.getString(R.string.text_enter)
            setText(today)
            selectAll()
        }
        MaterialAlertDialogBuilder(skin)
            .setTitle(act.getString(R.string.text_title))
            .setMessage(act.getString(R.string.text_note))
            .setView(UiTokens.inQuestion(input))
            .setPositiveButton(act.getString(R.string.place)) { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    host.inkOverlay.addTextStamp(nx, ny, txt)
                }
            }
            .setNeutralButton(act.getString(R.string.today)) { _, _ ->
                host.inkOverlay.addTextStamp(nx, ny, today)
            }
            .setNegativeButton(act.getString(R.string.cancel), null)
            .show()
    }

    fun promptStickyNote(host: ReaderSheetsHost, nx: Float, ny: Float) {
        val act = host.activity
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val input = EditText(skin).apply {
            hint = act.getString(R.string.note_enter)
            minLines = 2
        }
        MaterialAlertDialogBuilder(skin)
            .setTitle(act.getString(R.string.note_title))
            .setMessage(act.getString(R.string.note_note))
            .setView(UiTokens.inQuestion(input))
            .setPositiveButton(act.getString(R.string.place)) { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    host.inkOverlay.addStickyNote(nx, ny, txt)
                }
            }
            .setNegativeButton(act.getString(R.string.cancel), null)
            .show()
    }

    fun showSignatureLibrarySheet(host: ReaderSheetsHost, onPick: (SavedSignature) -> Unit) {
        val act = host.activity
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(20), host.dp(16), host.dp(20), host.dp(24))
        }
        container.addView(TextView(skin).apply {
            text = act.getString(R.string.signatures)
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(4))
        })
        container.addView(TextView(skin).apply {
            text = act.getString(R.string.signatures_note)
            textSize = 12.5f
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(12))
        })

        val newBtn = TextView(skin).apply {
            text = act.getString(R.string.signature_new)
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(46)
            background = UiTokens.rippleBg(skin, UiTokens.BRAND_PRIMARY, 10)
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
            container.addView(TextView(skin).apply {
                text = act.getString(R.string.signatures_none)
                textSize = 13f
                setTextColor(UiTokens.color(ui.TEXT_MUTED))
                setPadding(0, host.dp(4), 0, host.dp(8))
            })
        } else {
            for (sig in saved) {
                val row = LinearLayout(skin).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(skin, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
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
                row.addView(TextView(skin).apply {
                    text = sig.name
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                })
                row.addView(host.makeMiniPill(act.getString(R.string.delete)) {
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
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val box = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(host.dp(16), host.dp(12), host.dp(16), host.dp(8))
        }
        val nameInput = EditText(skin).apply {
            hint = act.getString(R.string.signature_label)
            setText(act.getString(R.string.signature_mine))
        }
        val pad = InkOverlayView(skin).apply {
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

        MaterialAlertDialogBuilder(skin)
            .setTitle(act.getString(R.string.signature_draw))
            .setMessage(act.getString(R.string.signature_how))
            .setView(box)
            .setPositiveButton(act.getString(R.string.signature_save)) { _, _ ->
                val raw = pad.getAllStrokes()[0]?.map { it.points } ?: emptyList()
                val sig = SignatureStore.save(act, nameInput.text.toString().ifBlank { act.getString(R.string.signature_mine) }, raw)
                if (sig != null) {
                    onSaved(sig)
                } else {
                    Toast.makeText(act, act.getString(R.string.signature_empty), Toast.LENGTH_SHORT).show()
                }
            }
            .setNeutralButton(act.getString(R.string.cancel), null)
            .show()
    }

    fun showFormFillSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val srcUri = host.currentDocUri ?: return
        val pw = host.currentPassword
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(18), host.dp(14), host.dp(18), host.dp(22))
        }
        container.addView(TextView(skin).apply {
            text = act.getString(R.string.form_title)
            textSize = 17.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            setPadding(0, 0, 0, host.dp(8))
        })
        val statusLbl = TextView(skin).apply {
            text = act.getString(R.string.loading)
            textSize = 13f
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            setPadding(0, 0, 0, host.dp(10))
        }
        container.addView(statusLbl)

        val fieldsBox = LinearLayout(skin).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(skin).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (act.resources.displayMetrics.heightPixels * 0.50f).toInt(),
            )
            addView(fieldsBox)
        }
        container.addView(scroll)

        val flattenBox = CheckBox(skin).apply {
            text = act.getString(R.string.form_fixed)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 13f
            setPadding(0, host.dp(8), 0, host.dp(8))
            visibility = View.GONE
        }
        container.addView(flattenBox)

        val saveBtn = TextView(skin).apply {
            text = act.getString(R.string.form_save)
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(48)
            background = UiTokens.rippleBg(skin, UiTokens.BRAND_PRIMARY, 12)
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
                    statusLbl.text = act.getString(R.string.form_none)
                    return@runOnUiThread
                }
                statusLbl.text = act.resources.getQuantityString(R.plurals.form_found, fields.size, fields.size)
                flattenBox.visibility = View.VISIBLE
                saveBtn.visibility = View.VISIBLE
                val getters = LinkedHashMap<String, () -> String>()

                for (f in fields) {
                    if (f.fieldType == "checkbox") {
                        val cb = CheckBox(skin).apply {
                            text = f.label
                            isChecked = f.value == "true"
                            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
                            textSize = 14f
                            setPadding(host.dp(4), host.dp(8), host.dp(4), host.dp(8))
                        }
                        fieldsBox.addView(cb)
                        getters[f.fullyQualifiedName] = { if (cb.isChecked) "true" else "false" }
                    } else if ((f.fieldType == "choice" || f.fieldType == "radio") && f.options.isNotEmpty()) {
                        fieldsBox.addView(TextView(skin).apply {
                            text = f.label
                            textSize = 12.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                            setPadding(0, host.dp(8), 0, host.dp(4))
                        })
                        val items = ArrayList<String>(f.options.size + 1).apply {
                            add("")
                            addAll(f.options)
                            // (A combo box can hold something that isn't one of its choices.)
                            if (f.fieldType == "choice" && f.value.isNotBlank() && none { it.equals(f.value, ignoreCase = true) }) add(f.value)
                        }
                        val adapter = ArrayAdapter(skin, android.R.layout.simple_spinner_item, items).apply {
                            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
                        }
                        val sp = Spinner(skin).apply {
                            this.adapter = adapter
                            background = UiTokens.shapeBg(skin, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
                            setPadding(host.dp(10), host.dp(6), host.dp(10), host.dp(6))
                            val idx = items.indexOf(f.value).takeIf { it >= 0 }
                                ?: items.indexOfFirst { it.equals(f.value, ignoreCase = true) }
                            if (idx >= 0) setSelection(idx)
                        }
                        fieldsBox.addView(sp)
                        getters[f.fullyQualifiedName] = { sp.selectedItem?.toString() ?: "" }
                    } else {
                        fieldsBox.addView(TextView(skin).apply {
                            text = if (f.options.isNotEmpty()) "${f.label} (${f.options.joinToString(", ")})" else f.label
                            textSize = 12.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                            setPadding(0, host.dp(8), 0, host.dp(4))
                        })
                        val isMultiline = f.fieldType == "multiline"
                        val ed = EditText(skin).apply {
                            setText(f.value)
                            hint = f.label
                            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
                            setHintTextColor(UiTokens.color(ui.TEXT_MUTED))
                            textSize = 14f
                            background = UiTokens.shapeBg(skin, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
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
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val doc = synchronized(host.docLock) { host.document } ?: return
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        container.addView(TextView(skin).apply {
            text = act.getString(R.string.search_in_file)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, host.dp(10))
        })

        val bar = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 0, 0, host.dp(10)) }
        }
        val input = EditText(skin).apply {
            hint = act.getString(R.string.search_enter)
            setHintTextColor(UiTokens.color(ui.TEXT_MUTED))
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 14f
            isSingleLine = true
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            background = host.pillBg(ui.BG_CANVAS, host.dp(10).toFloat(), strokeColor = ui.BORDER_SUBTLE)
            setPadding(host.dp(12), host.dp(10), host.dp(12), host.dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, host.dp(8), 0)
            }
        }
        val goBtn = TextView(skin).apply {
            text = act.getString(R.string.search)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = host.pillBg(UiTokens.BRAND_PRIMARY, host.dp(10).toFloat())
            setPadding(host.dp(14), host.dp(11), host.dp(14), host.dp(11))
        }
        bar.addView(input)
        bar.addView(goBtn)
        container.addView(bar)

        val statusView = TextView(skin).apply {
            text = act.getString(R.string.search_note)
            textSize = 12.5f
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
            setPadding(0, 0, 0, host.dp(8))
        }
        container.addView(statusView)

        val resultsList = LinearLayout(skin).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(skin).apply {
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
            statusView.text = act.getString(R.string.searching)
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
                        act.getString(R.string.search_nothing, q)
                    } else {
                        act.resources.getQuantityString(R.plurals.search_found, totalMatches, totalMatches)
                    }
                    resultsList.removeAllViews()
                    for (hit in hits) {
                        val card = LinearLayout(skin).apply {
                            orientation = LinearLayout.VERTICAL
                            background = host.pillBg(ui.SURFACE_ELEVATED, host.dp(10).toFloat(), strokeColor = ui.BORDER_SUBTLE)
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
                        card.addView(TextView(skin).apply {
                            text = act.resources.getQuantityString(
                                R.plurals.search_hit, hit.matchCount, hit.matchCount, hit.pageIndex + 1
                            )
                            textSize = 12f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(ui.BRAND_SOFT))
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
                                        BackgroundColorSpan(UiTokens.color(ui.FOUND)),
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
                                    )
                                    span.setSpan(
                                        ForegroundColorSpan(UiTokens.color(ui.TEXT_PRIMARY)),
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE,
                                    )
                                }
                                p = lower.indexOf(ql, p + ql.length)
                            }
                        }
                        card.addView(TextView(skin).apply {
                            text = span
                            textSize = 13f
                            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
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
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val doc = synchronized(host.docLock) { host.document } ?: return
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        container.addView(TextView(skin).apply {
            text = act.getString(R.string.toc_title)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, host.dp(10))
        })
        val listBox = LinearLayout(skin).apply { orientation = LinearLayout.VERTICAL }
        val loading = TextView(skin).apply {
            text = act.getString(R.string.loading)
            textSize = 13.5f
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
            setPadding(0, host.dp(8), 0, host.dp(8))
        }
        listBox.addView(loading)
        val scroll = ScrollView(skin).apply {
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
                    listBox.addView(TextView(skin).apply {
                        text = act.getString(R.string.toc_none)
                        textSize = 13.5f
                        setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
                        setPadding(0, host.dp(10), 0, host.dp(10))
                    })
                    return@runOnUiThread
                }
                for (entry in entries) {
                    val row = LinearLayout(skin).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        background = host.pillBg(ui.SURFACE_ELEVATED, host.dp(10).toFloat())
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
                    row.addView(TextView(skin).apply {
                        text = entry.title
                        textSize = if (entry.level == 0) 14f else 13f
                        setTypeface(null, if (entry.level == 0) Typeface.BOLD else Typeface.NORMAL)
                        setTextColor(UiTokens.color(if (entry.level == 0) ui.TEXT_PRIMARY else ui.TEXT_SECONDARY))
                        maxLines = 2
                        ellipsize = TextUtils.TruncateAt.END
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    row.addView(TextView(skin).apply {
                        text = "${entry.pageIndex + 1}"
                        textSize = 12f
                        setTextColor(UiTokens.color(ui.BRAND_SOFT))
                        setPadding(host.dp(8), 0, 0, 0)
                    })
                    listBox.addView(row)
                }
            }
        }
    }

    fun showPageTextSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val doc = synchronized(host.docLock) { host.document } ?: return
        val curPage = host.pageIndex
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(16), host.dp(14), host.dp(16), host.dp(18))
        }
        val hdr = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, host.dp(10))
        }
        hdr.addView(TextView(skin).apply {
            text = act.getString(R.string.page_text_title, curPage + 1)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        var extracted = ""
        val copyBtn = host.makeMiniPill(act.getString(R.string.copy_all)) {
            if (extracted.isNotBlank()) {
                val cm = act.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("ZPDF", extracted))
                Toast.makeText(act, act.getString(R.string.copied), Toast.LENGTH_SHORT).show()
            }
        }
        val shareBtn = host.makeMiniPill(act.getString(R.string.share)) {
            if (extracted.isNotBlank()) {
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, extracted)
                }
                act.startActivity(Intent.createChooser(send, act.getString(R.string.share)))
            }
        }
        hdr.addView(copyBtn)
        hdr.addView(shareBtn)
        container.addView(hdr)

        val textView = TextView(skin).apply {
            text = act.getString(R.string.loading)
            textSize = 14f
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            setTextIsSelectable(true)
            setLineSpacing(4f, 1.25f)
            setPadding(host.dp(12), host.dp(12), host.dp(12), host.dp(12))
            background = host.pillBg(ui.BG_CANVAS, host.dp(12).toFloat(), strokeColor = ui.BORDER_SUBTLE)
        }
        val scroll = ScrollView(skin).apply {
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
                        textView.text = act.getString(R.string.recognizing)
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
                    txt.isNotBlank() && usedOcr -> act.getString(R.string.text_recognized, txt)
                    txt.isNotBlank() -> txt
                    else -> act.getString(R.string.text_none)
                }
            }
        }
    }

    fun showThumbnailGridSheet(host: ReaderSheetsHost) {
        val act = host.activity
        val skin = host.skin
        val ui = UiTokens.of(skin)
        val total = host.pageCount
        if (total <= 0) return
        val isPdf = synchronized(host.docLock) { host.document?.formatBadge == "PDF" }
        val ops = MutableList(total) { PageOrganizeOp(it, 0) }
        var organizeMode = false

        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(host.dp(12), host.dp(14), host.dp(12), host.dp(16))
        }
        val hdr = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(host.dp(6), 0, host.dp(6), host.dp(10))
        }
        val titleLbl = TextView(skin).apply {
            text = act.getString(R.string.all_pages, total)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 16f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        lateinit var gridAdapter: ThumbnailGridAdapter
        lateinit var organizeBtn: TextView
        lateinit var saveOrgBtn: TextView

        saveOrgBtn = TextView(skin).apply {
            text = act.getString(R.string.save_pdf)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = host.dp(40)
            visibility = View.GONE
            background = UiTokens.rippleBg(skin, UiTokens.BRAND_PRIMARY, 10)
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

        organizeBtn = host.makeMiniPill(act.getString(R.string.organize)) {
            organizeMode = !organizeMode
            organizeBtn.text = if (organizeMode) act.getString(R.string.cancel) else act.getString(R.string.organize)
            saveOrgBtn.visibility = if (organizeMode) View.VISIBLE else View.GONE
            titleLbl.text = if (organizeMode) act.getString(R.string.organize_hint) else act.getString(R.string.all_pages, total)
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
                val actions = mutableListOf(R.string.rotate)
                if (pos > 0) actions.add(R.string.move_left)
                if (pos < ops.size - 1) actions.add(R.string.move_right)
                if (ops.size > 1) actions.add(R.string.page_delete)
                MaterialAlertDialogBuilder(skin)
                    .setTitle(act.getString(R.string.page_was, pos + 1, item.sourcePageIndex + 1))
                    .setItems(actions.map { act.getString(it) }.toTypedArray()) { _, which ->
                        when (actions[which]) {
                            R.string.rotate -> ops[pos] = item.copy(extraRotationDeg = (item.extraRotationDeg + 90) % 360)
                            R.string.move_left -> {
                                val prev = ops[pos - 1]
                                ops[pos - 1] = item
                                ops[pos] = prev
                            }
                            R.string.move_right -> {
                                val next = ops[pos + 1]
                                ops[pos + 1] = item
                                ops[pos] = next
                            }
                            R.string.page_delete -> ops.removeAt(pos)
                        }
                        titleLbl.text = act.getString(R.string.organize_hint)
                        gridAdapter.notifyDataSetChanged()
                    }
                    .show()
            }
        }

        val grid = RecyclerView(skin).apply {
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
