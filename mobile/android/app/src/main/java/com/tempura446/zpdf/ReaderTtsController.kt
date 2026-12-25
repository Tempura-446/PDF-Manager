// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.graphics.Typeface
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.util.concurrent.ExecutorService

/**
 * Encapsulates Offline Read-Out-Loud (TTS) playback, speed control, and auto-page advance.
 */
internal class ReaderTtsController(
    private val activity: Activity,
    private val skin: () -> Context,
    private val renderExecutor: ExecutorService,
    private val docLock: Any,
    private val getDocument: () -> OfflineDocument?,
    private val getPageIndex: () -> Int,
    private val getPageCount: () -> Int,
    private val goToPage: (Int) -> Unit,
    private val dp: (Int) -> Int,
    private val makeMiniPill: (String, () -> Unit) -> TextView,
) {
    private val ui get() = UiTokens.of(skin())
    lateinit var ttsBar: LinearLayout
        private set
    private lateinit var ttsStatusLabel: TextView
    private lateinit var ttsSpeedBtn: TextView
    private var ttsEngine: TextToSpeech? = null
    private var ttsReady = false
    private var ttsSpeaking = false
    val isSpeaking: Boolean get() = ttsSpeaking
    private var ttsRate = 1.0f

    /** Built again (for day or night, or another language), it shows what it showed. */
    fun buildTtsBar(): LinearLayout {
        val bar = LinearLayout(skin()).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            visibility = if (ttsSpeaking) View.VISIBLE else View.GONE
            background = UiTokens.shapeBg(skin(), ui.SURFACE_FLOATING, 14, ui.ACCENT_GREEN)
            setPadding(dp(12), dp(8), dp(10), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP,
            ).apply { setMargins(dp(12), dp(64), dp(12), 0) }
        }
        ttsStatusLabel = TextView(skin()).apply {
            text = if (ttsSpeaking) ttsStatusLabel.text else activity.getString(R.string.read_aloud)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.ACCENT_GREEN))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        ttsSpeedBtn = makeMiniPill("${ttsRate}x") {
            ttsRate = when {
                ttsRate < 1.1f -> 1.25f
                ttsRate < 1.4f -> 1.5f
                ttsRate < 1.65f -> 1.75f
                else -> 1.0f
            }
            ttsSpeedBtn.text = "${ttsRate}x"
            ttsEngine?.setSpeechRate(ttsRate)
            if (ttsSpeaking) speakCurrentPage()
        }
        val stopBtn = makeMiniPill(activity.getString(R.string.stop)) { stopReadAloud() }
        bar.addView(ttsStatusLabel)
        bar.addView(ttsSpeedBtn)
        bar.addView(stopBtn)
        ttsBar = bar
        return bar
    }

    fun toggleReadAloud() {
        if (ttsSpeaking) {
            stopReadAloud()
            return
        }
        if (ttsEngine == null) {
            ttsSpeaking = true
            ttsStatusLabel.text = activity.getString(R.string.voice_starting)
            ttsBar.visibility = View.VISIBLE
            ttsEngine = TextToSpeech(activity) { status ->
                if (status == TextToSpeech.SUCCESS) {
                    ttsReady = true
                    ttsEngine?.setSpeechRate(ttsRate)
                    ttsEngine?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                        override fun onStart(utteranceId: String?) {}
                        override fun onError(utteranceId: String?) {}
                        override fun onDone(utteranceId: String?) {
                            activity.runOnUiThread {
                                if (!ttsSpeaking || activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                                val cur = getPageIndex()
                                if (cur + 1 < getPageCount()) {
                                    goToPage(cur + 1)
                                    speakCurrentPage()
                                } else {
                                    stopReadAloud()
                                }
                            }
                        }
                    })
                    activity.runOnUiThread {
                        if (ttsSpeaking && !activity.isFinishing && !activity.isDestroyed && !renderExecutor.isShutdown) {
                            speakCurrentPage()
                        }
                    }
                } else {
                    activity.runOnUiThread {
                        ttsSpeaking = false
                        ttsReady = false
                        try { ttsEngine?.shutdown() } catch (_: Exception) {}
                        ttsEngine = null
                        if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                        ttsBar.visibility = View.GONE
                        Toast.makeText(activity, activity.getString(R.string.voice_none), Toast.LENGTH_LONG).show()
                    }
                }
            }
        } else if (ttsReady) {
            speakCurrentPage()
        }
    }

    fun speakCurrentPage() {
        if (activity.isFinishing || activity.isDestroyed || renderExecutor.isShutdown) return
        val doc = synchronized(docLock) { getDocument() } ?: return
        val targetPage = getPageIndex()
        val total = getPageCount()
        ttsSpeaking = true
        ttsBar.visibility = View.VISIBLE
        ttsStatusLabel.text = activity.getString(R.string.voice_page, targetPage + 1, total)
        renderExecutor.execute {
            val text = try {
                doc.extractPageText(targetPage).replace(Regex("\\s+"), " ").trim()
            } catch (_: Exception) {
                ""
            }
            activity.runOnUiThread {
                if (!ttsSpeaking || activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                if (text.isBlank()) {
                    if (targetPage + 1 < getPageCount()) {
                        goToPage(targetPage + 1)
                        speakCurrentPage()
                    } else {
                        Toast.makeText(activity, activity.getString(R.string.text_none), Toast.LENGTH_SHORT).show()
                        stopReadAloud()
                    }
                    return@runOnUiThread
                }
                val clipped = if (text.length > 3600) text.substring(0, 3600) else text
                ttsEngine?.setSpeechRate(ttsRate)
                ttsEngine?.speak(clipped, TextToSpeech.QUEUE_FLUSH, null, "zpdf_page_$targetPage")
            }
        }
    }

    fun stopReadAloud() {
        ttsSpeaking = false
        try { ttsEngine?.stop() } catch (_: Exception) {}
        if (::ttsBar.isInitialized) ttsBar.visibility = View.GONE
    }

    fun shutdown() {
        stopReadAloud()
        try { ttsEngine?.shutdown() } catch (_: Exception) {}
        ttsEngine = null
    }
}
