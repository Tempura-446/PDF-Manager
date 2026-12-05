// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.text.InputType
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import android.text.SpannableString
import android.text.Spanned
import android.text.TextUtils
import android.text.style.BackgroundColorSpan
import android.text.style.ForegroundColorSpan
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * ZPDF Pro Native Offline Reader 3.0.
 *
 * - Continuous Vertical Scroll mode (default) + Single-Page LTR + Manga RTL flip mode
 * - Multi-page LruCache + background neighbor prefetch (+1, +2, -1)
 * - Smart double-tap zoom (1x <-> 2.5x at tap point), clamped pan, and high-DPI zoom re-render
 * - Light / Sepia / Night / AMOLED themes, Auto-Crop white margins, Rotate 90°, Keep Screen On
 * - Tap-center Immersive Fullscreen, 3-column Thumbnail Grid Jump Sheet, persistent bookmarks & resume
 * - Supports PDF, CBZ comics/manga, Images, and Text/Markdown 100% offline
 */
class OfflinePdfActivity : AppCompatActivity() {

    private lateinit var rootFrame: FrameLayout
    private lateinit var verticalRecycler: RecyclerView
    private lateinit var singlePageView: ZoomPdfImageView
    private lateinit var inkOverlay: InkOverlayView
    private lateinit var annotateBar: LinearLayout
    private lateinit var ttsBar: LinearLayout
    private lateinit var ttsStatusLabel: TextView
    private lateinit var ttsSpeedBtn: TextView
    private lateinit var topBar: LinearLayout
    private lateinit var bottomDock: LinearLayout
    private lateinit var titleView: TextView
    private lateinit var formatBadgeView: TextView
    private lateinit var pageLabel: TextView
    private lateinit var themePill: TextView
    private lateinit var starBtn: ImageButton
    private lateinit var pageSeek: SeekBar

    private val renderExecutor = Executors.newFixedThreadPool(2)
    private val docLock = Any()
    private var document: OfflineDocument? = null
    private val bitmapCache = PageBitmapCache()
    private val renderGen = AtomicInteger(0)

    private var currentDocUri: Uri? = null
    private var currentDocKey: String? = null
    private var currentPassword: String? = null
    private var pageIndex = 0
    private var pageCount = 0

    // Offline Read Out Loud (TTS) state
    private var ttsEngine: TextToSpeech? = null
    private var ttsReady = false
    private var ttsSpeaking = false
    private var ttsRate = 1.0f

    // Offline Page Organizer state
    private var pendingOrganizeOps: List<PageOrganizeOp>? = null

    // Reading preferences
    private var readingMode = MODE_VERTICAL // 0=Vertical, 1=Flip LTR, 2=Manga RTL
    private var themeMode = THEME_LIGHT     // 0=Light, 1=Sepia, 2=Night, 3=AMOLED
    private var cropMargins = false
    private var rotationDeg = 0
    private var keepScreenOn = false
    private var barsVisible = true
    private var annotateMode = false
    private var userScrubbing = false

    private var verticalAdapter: VerticalPageAdapter? = null
    private var verticalLayoutManager: LinearLayoutManager? = null

    private val openDocLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null) {
                try {
                    contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                } catch (_: Exception) {
                }
                openDocumentUri(uri)
            } else if (document == null) {
                finish()
            }
        }

    private val saveAnnotatedLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            val srcUri = currentDocUri ?: return@registerForActivityResult
            if (destUri == null) return@registerForActivityResult
            val strokes = inkOverlay.getAllStrokes()
            val stamps = inkOverlay.getAllTextStamps()
            val notes = inkOverlay.getAllStickyNotes()
            val redactions = inkOverlay.getAllRedactions()
            if (strokes.isEmpty() && stamps.isEmpty() && notes.isEmpty() && redactions.isEmpty()) {
                return@registerForActivityResult
            }
            val pw = currentPassword
            Toast.makeText(
                this,
                if (redactions.isNotEmpty()) "Applying permanent redactions & annotations…" else "Saving annotated PDF…",
                Toast.LENGTH_SHORT
            ).show()
            renderExecutor.execute {
                try {
                    val count = MobilePdfTools.burnInkAnnotations(
                        this,
                        srcUri,
                        destUri,
                        strokes,
                        pw,
                        stamps,
                        notes,
                        redactions,
                    )
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        inkOverlay.clearAll()
                        setAnnotateMode(false)
                        Toast.makeText(this, "Saved $count annotation(s) into PDF!", Toast.LENGTH_LONG).show()
                        openDocumentUri(destUri)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Save failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    private val exportPagePngLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("image/png")) { destUri ->
            val srcUri = currentDocUri ?: return@registerForActivityResult
            if (destUri == null) return@registerForActivityResult
            val targetPage = pageIndex
            val pw = currentPassword
            Toast.makeText(this, "Exporting page ${targetPage + 1} as high-res PNG…", Toast.LENGTH_SHORT).show()
            renderExecutor.execute {
                try {
                    val (w, h) = MobilePdfTools.exportPageAsImage(
                        this,
                        srcUri,
                        targetPage,
                        destUri,
                        Bitmap.CompressFormat.PNG,
                        password = pw,
                    )
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Exported page ${targetPage + 1} (${w}x${h} PNG)!", Toast.LENGTH_LONG).show()
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "PNG export failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    private val saveOrganizedLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            val srcUri = currentDocUri
            val ops = pendingOrganizeOps
            pendingOrganizeOps = null
            if (srcUri == null || destUri == null || ops.isNullOrEmpty()) return@registerForActivityResult
            val pw = currentPassword
            Toast.makeText(this, "Saving organized PDF (${ops.size} pages)…", Toast.LENGTH_SHORT).show()
            renderExecutor.execute {
                try {
                    val count = MobilePdfTools.organizePages(this, srcUri, destUri, ops, pw)
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Saved organized PDF ($count pages)!", Toast.LENGTH_LONG).show()
                        openDocumentUri(destUri)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Organize failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    private var pendingFormValues: Map<String, String>? = null
    private var pendingFormFlatten: Boolean = false

    private val saveFilledFormLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            val srcUri = currentDocUri
            val vals = pendingFormValues
            val flatten = pendingFormFlatten
            pendingFormValues = null
            if (srcUri == null || destUri == null || vals == null) return@registerForActivityResult
            val pw = currentPassword
            Toast.makeText(this, "Saving filled PDF form…", Toast.LENGTH_SHORT).show()
            renderExecutor.execute {
                try {
                    val count = MobilePdfTools.fillFormFields(this, srcUri, destUri, vals, flatten, pw)
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(
                            this,
                            "Saved $count filled field(s)${if (flatten) " (flattened)" else ""}!",
                            Toast.LENGTH_LONG
                        ).show()
                        openDocumentUri(destUri)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Form save failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val prefs = readerPrefs()
        readingMode = prefs.getInt("reading_mode", MODE_VERTICAL)
        themeMode = prefs.getInt("theme_mode", THEME_LIGHT)
        cropMargins = prefs.getBoolean("crop_margins", false)
        keepScreenOn = prefs.getBoolean("keep_screen_on", false)
        applyKeepScreenOn()

        rootFrame = FrameLayout(this).apply {
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
        }

        // 1. Continuous Vertical Scroll Surface
        verticalLayoutManager = LinearLayoutManager(this, LinearLayoutManager.VERTICAL, false)
        verticalRecycler = RecyclerView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            layoutManager = verticalLayoutManager
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
            setHasFixedSize(false)
            itemAnimator = null
            addOnScrollListener(object : RecyclerView.OnScrollListener() {
                override fun onScrolled(rv: RecyclerView, dx: Int, dy: Int) {
                    if (userScrubbing || pageCount <= 0) return
                    val lm = verticalLayoutManager ?: return
                    val first = lm.findFirstVisibleItemPosition()
                    val last = lm.findLastVisibleItemPosition()
                    if (first != RecyclerView.NO_POSITION) {
                        val mid = ((first + max(first, last)) / 2).coerceIn(0, pageCount - 1)
                        if (mid != pageIndex) {
                            onPageChanged(mid, scrollVertical = false)
                            prefetchAround(mid)
                        }
                    }
                }
            })
        }

        // 2. Single-Page / Manga Flip Zoom Surface
        singlePageView = ZoomPdfImageView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
            onSwipePage = { delta ->
                val step = if (readingMode == MODE_MANGA_RTL) -delta else delta
                goToPage(pageIndex + step)
            }
            onCenterTap = { toggleBars() }
            onZoomSettled = { scale ->
                if (scale > 1.35f && pageCount > 0) {
                    val hiW = min(3840, (resources.displayMetrics.widthPixels * scale).toInt())
                    if (hiW > defaultPageWidthPx()) {
                        renderSinglePage(pageIndex, targetW = hiW, resetZoom = false)
                    }
                }
            }
        }

        // 3. Top Floating Translucent Header Bar (48dp vector icon touch targets, zero emojis)
        topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.SURFACE_FLOATING, 0, UiTokens.BORDER_SUBTLE)
            setPadding(dp(6), dp(8), dp(6), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
            )
        }
        val backBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_back, "Back to Library", fillHex = UiTokens.SURFACE_CARD
        ) { finish() }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(6), 0, dp(6), 0)
            }
        }
        formatBadgeView = TextView(this).apply {
            text = "PDF"
            textSize = 10.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.BRAND_PRIMARY, 6)
            setPadding(dp(6), dp(2), dp(6), dp(2))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, dp(8), 0) }
        }
        titleView = TextView(this).apply {
            text = "ZPDF Reader"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 15.5f
            setTypeface(null, Typeface.BOLD)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        titleCol.addView(formatBadgeView)
        titleCol.addView(titleView)

        val searchBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_search, "Search Document", fillHex = UiTokens.SURFACE_CARD
        ) { showSearchSheet() }
        val gridBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_grid, "Page Thumbnails (long-press for Table of Contents)", fillHex = UiTokens.SURFACE_CARD
        ) { showThumbnailGridSheet() }.apply {
            setOnLongClickListener {
                showTocSheet()
                true
            }
        }
        starBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_star_outline, "Bookmark Page", fillHex = UiTokens.SURFACE_CARD
        ) { toggleBookmark() }.apply {
            setOnLongClickListener {
                showBookmarksDialog()
                true
            }
        }
        val settingsBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_settings, "Reading Settings and Tools", fillHex = UiTokens.SURFACE_CARD
        ) { showSettingsSheet() }

        topBar.addView(backBtn)
        topBar.addView(titleCol)
        topBar.addView(searchBtn)
        topBar.addView(gridBtn)
        topBar.addView(starBtn)
        topBar.addView(settingsBtn)

        // 4. Bottom Floating Scrubber & Theme Dock
        bottomDock = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.SURFACE_FLOATING, 18, UiTokens.BORDER_SUBTLE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            ).apply {
                setMargins(dp(12), 0, dp(12), dp(12))
            }
        }

        pageSeek = SeekBar(this).apply {
            max = 0
            contentDescription = "Page scrubber"
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                    if (fromUser && pageCount > 0) {
                        pageLabel.text = "Page ${progress + 1} / $pageCount"
                    }
                }
                override fun onStartTrackingTouch(sb: SeekBar?) {
                    userScrubbing = true
                }
                override fun onStopTrackingTouch(sb: SeekBar?) {
                    userScrubbing = false
                    if (sb != null && pageCount > 0) goToPage(sb.progress)
                }
            })
        }

        val dockRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(2), 0, 0)
        }
        val prevBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_chevron_left, "Previous Page", sizeDp = 44, iconPaddingDp = 10
        ) {
            val step = if (readingMode == MODE_MANGA_RTL) 1 else -1
            goToPage(pageIndex + step)
        }
        pageLabel = TextView(this).apply {
            text = "Opening…"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            contentDescription = "Jump to page"
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { promptJumpPage() }
        }
        themePill = makeMiniPill(themeName(themeMode)) {
            themeMode = (themeMode + 1) % 4
            readerPrefs().edit().putInt("theme_mode", themeMode).apply()
            applyReadingTheme()
        }
        val nextBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_chevron_right, "Next Page", sizeDp = 44, iconPaddingDp = 10
        ) {
            val step = if (readingMode == MODE_MANGA_RTL) -1 else 1
            goToPage(pageIndex + step)
        }

        dockRow.addView(prevBtn)
        dockRow.addView(pageLabel)
        dockRow.addView(themePill)
        dockRow.addView(nextBtn)

        bottomDock.addView(pageSeek)
        bottomDock.addView(dockRow)

        // 5. Interactive Freehand Ink / Highlighter / Signature / Text Stamp Overlay & Toolbar
        inkOverlay = InkOverlayView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            visibility = View.GONE
            pageRectProvider = { singlePageView.getDisplayedPageRect() }
            onRequestTextStamp = { nx, ny -> promptTextStamp(nx, ny) }
            onRequestStickyNote = { nx, ny -> promptStickyNote(nx, ny) }
        }
        annotateBar = buildAnnotateBar()
        ttsBar = buildTtsBar()

        rootFrame.addView(verticalRecycler)
        rootFrame.addView(singlePageView)
        rootFrame.addView(inkOverlay)
        rootFrame.addView(topBar)
        rootFrame.addView(bottomDock)
        rootFrame.addView(annotateBar)
        rootFrame.addView(ttsBar)
        setContentView(rootFrame)

        // Edge-to-edge system bar insets (Android 15 safe!)
        ViewCompat.setOnApplyWindowInsetsListener(rootFrame) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            topBar.setPadding(dp(8) + bars.left, dp(10) + bars.top, dp(8) + bars.right, dp(10))
            (bottomDock.layoutParams as FrameLayout.LayoutParams).setMargins(
                dp(12) + bars.left, 0, dp(12) + bars.right, dp(12) + bars.bottom
            )
            bottomDock.requestLayout()
            (annotateBar.layoutParams as FrameLayout.LayoutParams).setMargins(
                dp(10) + bars.left, 0, dp(10) + bars.right, dp(12) + bars.bottom
            )
            annotateBar.requestLayout()
            (ttsBar.layoutParams as FrameLayout.LayoutParams).setMargins(
                dp(12) + bars.left, dp(64) + bars.top, dp(12) + bars.right, 0
            )
            ttsBar.requestLayout()
            verticalRecycler.setPadding(0, dp(64) + bars.top, 0, dp(108) + bars.bottom)
            verticalRecycler.clipToPadding = false
            insets
        }

        applyReadingModeUi()
        applyReadingTheme()

        val uriStr = intent?.getStringExtra(EXTRA_PDF_URI)
        if (!uriStr.isNullOrBlank()) {
            openDocumentUri(Uri.parse(uriStr))
        } else if (intent?.data != null) {
            openDocumentUri(intent.data!!)
        } else {
            openDocLauncher.launch(SUPPORTED_MIMES)
        }
    }

    private fun readerPrefs() = getSharedPreferences("zpdf_reader_prefs", MODE_PRIVATE)
    private fun posPrefs() = getSharedPreferences("zpdf_offline_pos", MODE_PRIVATE)
    private fun bookmarkPrefs() = getSharedPreferences("zpdf_offline_bookmarks", MODE_PRIVATE)

    private fun openDocumentUri(uri: Uri, password: String? = null) {
        if (isFinishing || isDestroyed || renderExecutor.isShutdown) return
        currentDocUri = uri
        currentDocKey = uri.toString()
        currentPassword = password
        val displayName = DocumentOpener.queryDisplayName(this, uri)
        titleView.text = displayName
        pageLabel.text = if (password != null) "Unlocking…" else "Opening…"

        renderExecutor.execute {
            try {
                val opened = DocumentOpener.open(this, uri, password)
                val savedPage = posPrefs().getInt(uri.toString(), 0)
                val startIdx = savedPage.coerceIn(0, max(0, opened.pageCount - 1))

                synchronized(docLock) {
                    try { document?.close() } catch (_: Exception) {}
                    document = opened
                }
                bitmapCache.clear()
                renderGen.incrementAndGet()

                RecentDocsStore.recordOpen(
                    this,
                    uri = uri.toString(),
                    title = opened.title,
                    format = opened.formatBadge,
                    currentPage = startIdx,
                    totalPages = opened.pageCount,
                )

                // Generate and cache cover thumbnail asynchronously for Home Bookshelf
                if (opened.pageCount > 0) {
                    val cover = opened.renderPage(0, 260, cropMargins = false, rotationDeg = 0)
                    if (cover != null) {
                        RecentDocsStore.saveThumbnail(this, uri.toString(), cover)
                        cover.recycle()
                    }
                }

                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageCount = opened.pageCount
                    pageIndex = startIdx
                    titleView.text = opened.title
                    formatBadgeView.text = opened.formatBadge
                    pageSeek.max = max(0, pageCount - 1)
                    verticalAdapter = VerticalPageAdapter()
                    verticalRecycler.adapter = verticalAdapter
                    applyReadingModeUi()
                    goToPage(startIdx)
                }
            } catch (pw: PdfPasswordRequiredException) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageLabel.text = "Password required"
                    promptPdfPassword(uri, pw.wrongPassword)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageLabel.text = "Could not open file"
                    Toast.makeText(this, "Failed to open: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun promptPdfPassword(uri: Uri, wrongPassword: Boolean) {
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "Enter PDF password"
        }
        AlertDialog.Builder(this)
            .setTitle(if (wrongPassword) "Incorrect Password" else "Password-Protected PDF")
            .setMessage(
                if (wrongPassword) "That password didn't unlock this PDF. Please try again:"
                else "Enter the password to unlock and read this PDF 100% offline:"
            )
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("Unlock") { _, _ ->
                val entered = input.text.toString()
                if (entered.isNotEmpty()) {
                    openDocumentUri(uri, entered)
                } else {
                    promptPdfPassword(uri, wrongPassword = true)
                }
            }
            .setNegativeButton("Cancel") { _, _ ->
                if (document == null) finish()
            }
            .show()
    }

    private fun goToPage(targetIndex: Int) {
        if (pageCount <= 0) return
        val clamped = targetIndex.coerceIn(0, pageCount - 1)
        onPageChanged(clamped, scrollVertical = true)
        if (readingMode != MODE_VERTICAL || annotateMode) {
            renderSinglePage(clamped)
        }
        prefetchAround(clamped)
    }

    private fun onPageChanged(clamped: Int, scrollVertical: Boolean) {
        pageIndex = clamped
        if (::inkOverlay.isInitialized) inkOverlay.setCurrentPage(clamped)
        currentDocKey?.let { key ->
            posPrefs().edit().putInt(key, clamped).apply()
            RecentDocsStore.updateProgress(this, key, clamped, pageCount)
        }
        if (!userScrubbing) pageSeek.progress = clamped
        pageLabel.text = "Page ${clamped + 1} / $pageCount"
        updateStarButton()
        if (scrollVertical && readingMode == MODE_VERTICAL) {
            verticalLayoutManager?.scrollToPositionWithOffset(clamped, dp(8))
        }
    }

    private fun defaultPageWidthPx(): Int {
        val dm = resources.displayMetrics
        return max(1080, (dm.widthPixels * 1.35f).toInt()).coerceAtMost(2200)
    }

    private fun renderSinglePage(
        idx: Int,
        targetW: Int = defaultPageWidthPx(),
        resetZoom: Boolean = true,
    ) {
        if (isFinishing || isDestroyed || renderExecutor.isShutdown) return
        val gen = renderGen.get()
        val widthBucket = (targetW / 120) * 120
        val cacheKey = bitmapCache.key(idx, widthBucket, cropMargins, rotationDeg)
        bitmapCache.get(cacheKey)?.let { cached ->
            singlePageView.setPageBitmap(cached, resetZoom = resetZoom)
            applyReadingTheme()
            return
        }
        renderExecutor.execute {
            if (gen != renderGen.get()) return@execute
            val bmp = synchronized(docLock) {
                document?.renderPage(idx, targetW, cropMargins = cropMargins, rotationDeg = rotationDeg)
            } ?: return@execute
            bitmapCache.put(cacheKey, bmp)
            runOnUiThread {
                if (isFinishing || isDestroyed || gen != renderGen.get() || idx != pageIndex) return@runOnUiThread
                singlePageView.setPageBitmap(bmp, resetZoom = resetZoom)
                applyReadingTheme()
            }
        }
    }

    private fun prefetchAround(centerIdx: Int) {
        val gen = renderGen.get()
        val targetW = defaultPageWidthPx()
        val widthBucket = (targetW / 120) * 120
        for (delta in intArrayOf(1, 2, -1)) {
            val idx = centerIdx + delta
            if (idx !in 0 until pageCount) continue
            val k = bitmapCache.key(idx, widthBucket, cropMargins, rotationDeg)
            if (bitmapCache.get(k) != null) continue
            renderExecutor.execute {
                if (gen != renderGen.get()) return@execute
                if (bitmapCache.get(k) != null) return@execute
                val bmp = synchronized(docLock) {
                    document?.renderPage(idx, targetW, cropMargins = cropMargins, rotationDeg = rotationDeg)
                }
                if (bmp != null) bitmapCache.put(k, bmp)
            }
        }
    }

    private fun applyReadingModeUi() {
        val isVert = (readingMode == MODE_VERTICAL) && !annotateMode
        verticalRecycler.visibility = if (isVert) View.VISIBLE else View.GONE
        singlePageView.visibility = if (isVert) View.GONE else View.VISIBLE
        if (pageCount > 0) {
            if (isVert) {
                verticalAdapter?.notifyDataSetChanged()
                verticalLayoutManager?.scrollToPositionWithOffset(pageIndex, dp(8))
            } else {
                renderSinglePage(pageIndex)
            }
        }
    }

    private fun currentColorFilter(): ColorMatrixColorFilter? = when (themeMode) {
        THEME_SEPIA -> ColorMatrixColorFilter(
            ColorMatrix(
                floatArrayOf(
                    0.96f, 0f, 0f, 0f, 8f,
                    0f, 0.91f, 0f, 0f, 4f,
                    0f, 0f, 0.78f, 0f, 0f,
                    0f, 0f, 0f, 1f, 0f
                )
            )
        )
        THEME_NIGHT, THEME_AMOLED -> ColorMatrixColorFilter(
            ColorMatrix(
                floatArrayOf(
                    -1f, 0f, 0f, 0f, 255f,
                    0f, -1f, 0f, 0f, 255f,
                    0f, 0f, -1f, 0f, 255f,
                    0f, 0f, 0f, 1f, 0f
                )
            )
        )
        else -> null
    }

    private fun applyReadingTheme() {
        val bg = when (themeMode) {
            THEME_AMOLED -> Color.BLACK
            THEME_NIGHT -> Color.parseColor("#0E1117")
            THEME_SEPIA -> Color.parseColor("#1D1914")
            else -> Color.parseColor("#14171F")
        }
        rootFrame.setBackgroundColor(bg)
        verticalRecycler.setBackgroundColor(bg)
        singlePageView.setBackgroundColor(bg)
        singlePageView.colorFilter = currentColorFilter()
        themePill.text = themeName(themeMode)
        verticalAdapter?.notifyDataSetChanged()
    }

    private fun applyKeepScreenOn() {
        if (keepScreenOn) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun toggleBars() {
        barsVisible = !barsVisible
        val targetAlpha = if (barsVisible) 1f else 0f
        if (barsVisible) {
            topBar.visibility = View.VISIBLE
            bottomDock.visibility = View.VISIBLE
        }
        if (!UiTokens.animationsEnabled(this)) {
            topBar.alpha = targetAlpha
            bottomDock.alpha = targetAlpha
            if (!barsVisible) {
                topBar.visibility = View.GONE
                bottomDock.visibility = View.GONE
            }
            return
        }
        val dur = if (barsVisible) 180L else 140L
        topBar.animate().alpha(targetAlpha).setDuration(dur).withEndAction {
            if (!barsVisible) topBar.visibility = View.GONE
        }.start()
        bottomDock.animate().alpha(targetAlpha).setDuration(dur).withEndAction {
            if (!barsVisible) bottomDock.visibility = View.GONE
        }.start()
    }

    private fun showSettingsSheet() {
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(20), dp(16), dp(20), dp(24))
        }

        // Drag handle
        container.addView(View(this).apply {
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(16))
            }
        })

        container.addView(sectionTitle("Reading Mode"))
        container.addView(
            optionRow(
                listOf("Vertical Scroll" to MODE_VERTICAL, "Page Flip" to MODE_FLIP_LTR, "Manga RTL" to MODE_MANGA_RTL),
                selected = readingMode
            ) { chosen ->
                readingMode = chosen
                readerPrefs().edit().putInt("reading_mode", chosen).apply()
                applyReadingModeUi()
                sheet.dismiss()
            }
        )

        container.addView(sectionTitle("Reading Theme"))
        container.addView(
            optionRow(
                listOf("Light" to THEME_LIGHT, "Sepia" to THEME_SEPIA, "Night" to THEME_NIGHT, "AMOLED" to THEME_AMOLED),
                selected = themeMode
            ) { chosen ->
                themeMode = chosen
                readerPrefs().edit().putInt("theme_mode", chosen).apply()
                applyReadingTheme()
                sheet.dismiss()
            }
        )

        container.addView(sectionTitle("Display & Tools"))
        val toolsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(4), 0, dp(12)) }
        }
        toolsRow.addView(toggleChip("Auto-Crop", cropMargins) {
            cropMargins = !cropMargins
            readerPrefs().edit().putBoolean("crop_margins", cropMargins).apply()
            bitmapCache.clear()
            renderGen.incrementAndGet()
            applyReadingModeUi()
            sheet.dismiss()
        })
        toolsRow.addView(toggleChip("Rotate 90°", rotationDeg != 0) {
            rotationDeg = (rotationDeg + 90) % 360
            bitmapCache.clear()
            renderGen.incrementAndGet()
            applyReadingModeUi()
            sheet.dismiss()
        })
        toolsRow.addView(toggleChip("Stay Awake", keepScreenOn) {
            keepScreenOn = !keepScreenOn
            readerPrefs().edit().putBoolean("keep_screen_on", keepScreenOn).apply()
            applyKeepScreenOn()
            sheet.dismiss()
        })
        container.addView(toolsRow)

        fun sheetAction(iconRes: Int, label: String, active: Boolean = false, onClick: () -> Unit): LinearLayout {
            return UiTokens.iconTextPill(this, iconRes, label, active = active, minHeightDp = 44, onClick = onClick).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(4), 0, dp(4), 0)
                }
            }
        }

        val actionsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(8)) }
        }
        actionsRow.addView(sheetAction(R.drawable.ic_zpdf_search, "Search") {
            sheet.dismiss()
            showSearchSheet()
        })
        actionsRow.addView(sheetAction(R.drawable.ic_zpdf_toc, "Contents") {
            sheet.dismiss()
            showTocSheet()
        })
        actionsRow.addView(sheetAction(R.drawable.ic_zpdf_text, "Copy Text") {
            sheet.dismiss()
            showPageTextSheet()
        })
        container.addView(actionsRow)

        val actionsRow2 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(8)) }
        }
        actionsRow2.addView(sheetAction(R.drawable.ic_zpdf_grid, "Pages") {
            sheet.dismiss()
            showThumbnailGridSheet()
        })
        actionsRow2.addView(sheetAction(R.drawable.ic_zpdf_star_outline, "Bookmarks") {
            sheet.dismiss()
            showBookmarksDialog()
        })
        actionsRow2.addView(sheetAction(R.drawable.ic_zpdf_share, "Share") {
            sheet.dismiss()
            shareCurrentDocument()
        })
        container.addView(actionsRow2)

        val isPdfDoc = synchronized(docLock) { document?.formatBadge == "PDF" }
        if (isPdfDoc) {
            val actionsRowExport = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, 0, 0, dp(8)) }
            }
            actionsRowExport.addView(sheetAction(R.drawable.ic_zpdf_tools, "Export Page PNG") {
                sheet.dismiss()
                exportPagePngLauncher.launch("ZPDF_Page_${pageIndex + 1}.png")
            })
            actionsRowExport.addView(sheetAction(R.drawable.ic_zpdf_text, "OCR Page Text") {
                sheet.dismiss()
                showPageTextSheet()
            })
            container.addView(actionsRowExport)
        }

        val actionsRow3 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(8)) }
        }
        actionsRow3.addView(sheetAction(R.drawable.ic_zpdf_edit, "Fill & Sign / Ink", active = annotateMode) {
            sheet.dismiss()
            val fmt = synchronized(docLock) { document?.formatBadge }
            if (fmt != "PDF") {
                Toast.makeText(this, "Fill & Sign and Ink saving are available for PDF files.", Toast.LENGTH_SHORT).show()
            } else {
                setAnnotateMode(!annotateMode)
            }
        })
        actionsRow3.addView(sheetAction(R.drawable.ic_zpdf_tools, "Fill PDF Form") {
            sheet.dismiss()
            val fmt = synchronized(docLock) { document?.formatBadge }
            if (fmt != "PDF") {
                Toast.makeText(this, "Interactive AcroForm filling is available for PDF files.", Toast.LENGTH_SHORT).show()
            } else {
                showFormFillSheet()
            }
        })
        container.addView(actionsRow3)

        val actionsRow4 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }
        actionsRow4.addView(sheetAction(R.drawable.ic_zpdf_text, if (ttsSpeaking) "Stop Read Aloud" else "Read Aloud", active = ttsSpeaking) {
            sheet.dismiss()
            toggleReadAloud()
        })
        actionsRow4.addView(sheetAction(R.drawable.ic_zpdf_share, "Send to Desktop") {
            sheet.dismiss()
            sendCurrentDocToDesktop()
        })
        container.addView(actionsRow4)

        sheet.setContentView(container)
        sheet.show()
    }

    private fun buildAnnotateBar(): LinearLayout {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.SURFACE_FLOATING, 18, UiTokens.BRAND_PRIMARY)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            ).apply { setMargins(dp(10), 0, dp(10), dp(12)) }
        }

        val row1 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, dp(8))
        }
        lateinit var penBtn: TextView
        lateinit var hiBtn: TextView
        lateinit var textBtn: TextView
        lateinit var noteBtn: TextView
        lateinit var redactBtn: TextView
        lateinit var signBtn: TextView
        fun refreshModePills() {
            val isSig = inkOverlay.pendingSignature != null
            val isRedact = !isSig && inkOverlay.redactMode
            val isNote = !isSig && !isRedact && inkOverlay.stickyNoteMode
            val isText = !isSig && !isRedact && !isNote && inkOverlay.textStampMode
            val isHi = !isSig && !isRedact && !isNote && !isText && inkOverlay.activeHighlighter
            val isPen = !isSig && !isRedact && !isNote && !isText && !isHi
            penBtn.background = UiTokens.rippleBg(this, if (isPen) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED, 10)
            hiBtn.background = UiTokens.rippleBg(this, if (isHi) "#D97706" else UiTokens.SURFACE_ELEVATED, 10)
            textBtn.background = UiTokens.rippleBg(this, if (isText) UiTokens.ACCENT_BLUE else UiTokens.SURFACE_ELEVATED, 10)
            noteBtn.background = UiTokens.rippleBg(this, if (isNote) "#CA8A04" else UiTokens.SURFACE_ELEVATED, 10)
            redactBtn.background = UiTokens.rippleBg(this, if (isRedact) "#DC2626" else UiTokens.SURFACE_ELEVATED, 10)
            signBtn.background = UiTokens.rippleBg(this, if (isSig) UiTokens.ACCENT_GREEN else UiTokens.SURFACE_ELEVATED, 10)
        }
        inkOverlay.onSignatureStamped = {
            refreshModePills()
            Toast.makeText(this, "Signature placed! Tap Save PDF when ready.", Toast.LENGTH_SHORT).show()
        }
        penBtn = makeMiniPill("Pen") {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            inkOverlay.activeColor = Color.parseColor("#EF4444")
            refreshModePills()
        }
        hiBtn = makeMiniPill("Highlight") {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = true
            inkOverlay.activeColor = Color.parseColor("#FACC15")
            refreshModePills()
        }
        textBtn = makeMiniPill("Text") {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = true
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            inkOverlay.activeColor = Color.parseColor("#111827")
            refreshModePills()
            Toast.makeText(this, "Tap anywhere on the page to place typed text or today's date.", Toast.LENGTH_SHORT).show()
        }
        noteBtn = makeMiniPill("Note") {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = true
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            refreshModePills()
            Toast.makeText(this, "Tap anywhere on the page to pin a PDF Sticky Note.", Toast.LENGTH_SHORT).show()
        }
        redactBtn = makeMiniPill("Redact") {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = true
            inkOverlay.activeHighlighter = false
            refreshModePills()
            Toast.makeText(this, "Drag a box over sensitive content to permanently redact on Save.", Toast.LENGTH_LONG).show()
        }
        signBtn = makeMiniPill("Sign") {
            showSignatureLibrarySheet { sig ->
                inkOverlay.textStampMode = false
                inkOverlay.stickyNoteMode = false
                inkOverlay.redactMode = false
                inkOverlay.activeHighlighter = false
                inkOverlay.activeColor = Color.parseColor("#111827")
                inkOverlay.pendingSignature = sig
                refreshModePills()
                Toast.makeText(this, "Tap anywhere on the page to stamp \"${sig.name}\".", Toast.LENGTH_SHORT).show()
            }
        }
        refreshModePills()
        row1.addView(penBtn)
        row1.addView(hiBtn)
        row1.addView(textBtn)
        row1.addView(noteBtn)
        row1.addView(redactBtn)
        row1.addView(signBtn)

        val colors = listOf(
            "#EF4444" to "Red",
            "#2563EB" to "Blue",
            "#111827" to "Black",
            "#FACC15" to "Yellow",
            "#22C55E" to "Green",
        )
        for ((hex, name) in colors) {
            val dot = View(this).apply {
                background = pillBg(hex, dp(12).toFloat(), strokeColor = "#FFFFFF")
                contentDescription = "Ink color $name"
                layoutParams = LinearLayout.LayoutParams(dp(22), dp(22)).apply { setMargins(dp(4), 0, dp(4), 0) }
                setOnClickListener {
                    inkOverlay.activeColor = Color.parseColor(hex)
                }
            }
            row1.addView(dot)
        }

        val row2 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row2.addView(makeMiniPill("Undo") { inkOverlay.undoLastStroke() })
        row2.addView(makeMiniPill("Clear") { inkOverlay.clearCurrentPage() })
        row2.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        row2.addView(TextView(this).apply {
            text = "Save PDF"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(14), dp(8), dp(14), dp(8))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(4), 0, dp(4), 0) }
            setOnClickListener {
                if (!inkOverlay.hasAnyStrokes()) {
                    Toast.makeText(this@OfflinePdfActivity, "Draw a highlight, signature, or text stamp first.", Toast.LENGTH_SHORT).show()
                } else {
                    val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
                    saveAnnotatedLauncher.launch("${base}_signed.pdf")
                }
            }
        })
        row2.addView(makeMiniPill("Done") { setAnnotateMode(false) })

        val row1Scroll = android.widget.HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
            addView(row1)
        }
        bar.addView(row1Scroll)
        bar.addView(row2)
        return bar
    }

    private fun promptTextStamp(nx: Float, ny: Float) {
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
        val input = EditText(this).apply {
            hint = "Type text, initials, or date…"
            setText(today)
            selectAll()
        }
        AlertDialog.Builder(this)
            .setTitle("Place Text / Date Stamp")
            .setMessage("Will be burned permanently as vector text into the PDF:")
            .setView(input)
            .setPositiveButton("Place") { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    inkOverlay.addTextStamp(nx, ny, txt)
                }
            }
            .setNeutralButton("Today ($today)") { _, _ ->
                inkOverlay.addTextStamp(nx, ny, today)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun promptStickyNote(nx: Float, ny: Float) {
        val input = EditText(this).apply {
            hint = "Enter sticky note comment…"
            minLines = 2
        }
        AlertDialog.Builder(this)
            .setTitle("Pin PDF Sticky Note")
            .setMessage("Saved as a standard PDF comment annotation (PDAnnotationText):")
            .setView(input)
            .setPositiveButton("Pin Note") { _, _ ->
                val txt = input.text.toString().trim()
                if (txt.isNotEmpty()) {
                    inkOverlay.addStickyNote(nx, ny, txt)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showSignatureLibrarySheet(onPick: (SavedSignature) -> Unit) {
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(20), dp(16), dp(20), dp(24))
        }
        container.addView(TextView(this).apply {
            text = "Saved Signatures"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, dp(4))
        })
        container.addView(TextView(this).apply {
            text = "Draw your signature once and stamp it onto any PDF with one tap."
            textSize = 12.5f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, dp(12))
        })

        val newBtn = TextView(this).apply {
            text = "+  Draw & Save New Signature"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(46)
            background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(12)) }
            setOnClickListener {
                sheet.dismiss()
                showDrawSignatureDialog { created -> onPick(created) }
            }
        }
        container.addView(newBtn)

        val saved = SignatureStore.list(this)
        if (saved.isEmpty()) {
            container.addView(TextView(this).apply {
                text = "No saved signatures yet. Tap above to draw and save your first signature."
                textSize = 13f
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, dp(4), 0, dp(8))
            })
        } else {
            for (sig in saved) {
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
                    setPadding(dp(14), dp(12), dp(10), dp(12))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT
                    ).apply { setMargins(0, dp(4), 0, dp(4)) }
                    setOnClickListener {
                        sheet.dismiss()
                        onPick(sig)
                    }
                }
                row.addView(TextView(this).apply {
                    text = "${sig.name}  (${sig.strokes.size} strokes)"
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                })
                row.addView(makeMiniPill("Delete") {
                    SignatureStore.delete(this@OfflinePdfActivity, sig.id)
                    sheet.dismiss()
                    showSignatureLibrarySheet(onPick)
                })
                container.addView(row)
            }
        }

        sheet.setContentView(container)
        sheet.show()
    }

    private fun showDrawSignatureDialog(onSaved: (SavedSignature) -> Unit) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(8))
        }
        val nameInput = EditText(this).apply {
            hint = "Signature label (e.g. Full Name, Initials)"
            setText("My Signature")
        }
        val pad = InkOverlayView(this).apply {
            setBackgroundColor(Color.WHITE)
            activeColor = Color.parseColor("#111827")
            activeHighlighter = false
            textStampMode = false
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(180)
            ).apply { setMargins(0, dp(10), 0, dp(6)) }
        }
        box.addView(nameInput)
        box.addView(pad)

        AlertDialog.Builder(this)
            .setTitle("Draw Signature")
            .setMessage("Sign with your finger or stylus inside the white box:")
            .setView(box)
            .setPositiveButton("Save & Stamp") { _, _ ->
                val raw = pad.getAllStrokes()[0]?.map { it.points } ?: emptyList()
                val sig = SignatureStore.save(this, nameInput.text.toString(), raw)
                if (sig != null) {
                    onSaved(sig)
                } else {
                    Toast.makeText(this, "Draw your signature first.", Toast.LENGTH_SHORT).show()
                }
            }
            .setNeutralButton("Cancel", null)
            .show()
    }

    private fun showFormFillSheet() {
        val srcUri = currentDocUri ?: return
        val pw = currentPassword
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(18), dp(14), dp(18), dp(22))
        }
        container.addView(TextView(this).apply {
            text = "Fill PDF Form (100% Offline)"
            textSize = 17.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, dp(8))
        })
        val statusLbl = TextView(this).apply {
            text = "Inspecting AcroForm fields…"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, dp(10))
        }
        container.addView(statusLbl)

        val fieldsBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.heightPixels * 0.50f).toInt()
            )
            addView(fieldsBox)
        }
        container.addView(scroll)

        val flattenBox = CheckBox(this).apply {
            text = "Flatten form fields (lock permanently into PDF)"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 13f
            setPadding(0, dp(8), 0, dp(8))
            visibility = View.GONE
        }
        container.addView(flattenBox)

        val saveBtn = TextView(this).apply {
            text = "Save Filled PDF"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.BRAND_PRIMARY, 12)
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(8), 0, 0) }
        }
        container.addView(saveBtn)

        sheet.setContentView(container)
        sheet.show()

        renderExecutor.execute {
            val fields = try {
                MobilePdfTools.inspectFormFields(this, srcUri, pw)
            } catch (_: Exception) {
                emptyList()
            }
            runOnUiThread {
                if (!sheet.isShowing) return@runOnUiThread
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
                        val cb = CheckBox(this).apply {
                            text = f.label
                            isChecked = f.value == "true"
                            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                            textSize = 14f
                            setPadding(dp(4), dp(8), dp(4), dp(8))
                        }
                        fieldsBox.addView(cb)
                        getters[f.fullyQualifiedName] = { if (cb.isChecked) "true" else "false" }
                    } else {
                        fieldsBox.addView(TextView(this).apply {
                            text = if (f.options.isNotEmpty()) "${f.label} (${f.options.joinToString(", ")})" else f.label
                            textSize = 12.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                            setPadding(0, dp(8), 0, dp(4))
                        })
                        val ed = EditText(this).apply {
                            setText(f.value)
                            hint = f.label
                            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                            setHintTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                            textSize = 14f
                            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                            setPadding(dp(12), dp(10), dp(12), dp(10))
                        }
                        fieldsBox.addView(ed)
                        getters[f.fullyQualifiedName] = { ed.text.toString() }
                    }
                }

                saveBtn.setOnClickListener {
                    val map = LinkedHashMap<String, String>()
                    for ((k, fn) in getters) map[k] = fn()
                    pendingFormValues = map
                    pendingFormFlatten = flattenBox.isChecked
                    sheet.dismiss()
                    val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
                    saveFilledFormLauncher.launch("${base}_filled.pdf")
                }
            }
        }
    }

    private fun buildTtsBar(): LinearLayout {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            visibility = View.GONE
            background = UiTokens.shapeBg(this@OfflinePdfActivity, UiTokens.SURFACE_FLOATING, 14, UiTokens.ACCENT_GREEN)
            setPadding(dp(12), dp(8), dp(10), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
            ).apply { setMargins(dp(12), dp(64), dp(12), 0) }
        }
        ttsStatusLabel = TextView(this).apply {
            text = "Read Aloud"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        ttsSpeedBtn = makeMiniPill("1.0x") {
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
        val stopBtn = makeMiniPill("Stop") { stopReadAloud() }
        bar.addView(ttsStatusLabel)
        bar.addView(ttsSpeedBtn)
        bar.addView(stopBtn)
        return bar
    }

    private fun toggleReadAloud() {
        if (ttsSpeaking) {
            stopReadAloud()
            return
        }
        if (ttsEngine == null) {
            ttsSpeaking = true
            ttsStatusLabel.text = "Starting offline voice…"
            ttsBar.visibility = View.VISIBLE
            ttsEngine = TextToSpeech(this) { status ->
                if (status == TextToSpeech.SUCCESS) {
                    ttsReady = true
                    ttsEngine?.setSpeechRate(ttsRate)
                    ttsEngine?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                        override fun onStart(utteranceId: String?) {}
                        override fun onError(utteranceId: String?) {}
                        override fun onDone(utteranceId: String?) {
                            runOnUiThread {
                                if (!ttsSpeaking || isFinishing || isDestroyed) return@runOnUiThread
                                if (pageIndex + 1 < pageCount) {
                                    goToPage(pageIndex + 1)
                                    speakCurrentPage()
                                } else {
                                    stopReadAloud()
                                }
                            }
                        }
                    })
                    runOnUiThread {
                        if (ttsSpeaking && !isFinishing && !isDestroyed && !renderExecutor.isShutdown) {
                            speakCurrentPage()
                        }
                    }
                } else {
                    runOnUiThread {
                        ttsSpeaking = false
                        ttsReady = false
                        try { ttsEngine?.shutdown() } catch (_: Exception) {}
                        ttsEngine = null
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        ttsBar.visibility = View.GONE
                        Toast.makeText(this, "Text-to-Speech engine unavailable on this device.", Toast.LENGTH_LONG).show()
                    }
                }
            }
        } else if (ttsReady) {
            speakCurrentPage()
        }
    }

    private fun speakCurrentPage() {
        if (isFinishing || isDestroyed || renderExecutor.isShutdown) return
        val doc = synchronized(docLock) { document } ?: return
        val targetPage = pageIndex
        ttsSpeaking = true
        ttsBar.visibility = View.VISIBLE
        ttsStatusLabel.text = "Reading Page ${targetPage + 1} / $pageCount"
        renderExecutor.execute {
            val text = try {
                doc.extractPageText(targetPage).replace(Regex("\\s+"), " ").trim()
            } catch (_: Exception) {
                ""
            }
            runOnUiThread {
                if (!ttsSpeaking || isFinishing || isDestroyed) return@runOnUiThread
                if (text.isBlank()) {
                    if (targetPage + 1 < pageCount) {
                        goToPage(targetPage + 1)
                        speakCurrentPage()
                    } else {
                        Toast.makeText(this, "No readable text found on this page.", Toast.LENGTH_SHORT).show()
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

    private fun stopReadAloud() {
        ttsSpeaking = false
        try { ttsEngine?.stop() } catch (_: Exception) {}
        if (::ttsBar.isInitialized) ttsBar.visibility = View.GONE
    }

    private fun sendCurrentDocToDesktop() {
        val uri = currentDocUri ?: return
        val activePc = PairedComputersStore.getActive(this)
        val url = activePc?.url?.trim()
        if (url.isNullOrBlank()) {
            Toast.makeText(this, "Pair ZPDF Desktop first from the Home screen Desktop button.", Toast.LENGTH_LONG).show()
            return
        }
        val targetLabel = activePc.name.ifBlank { "ZPDF Desktop" }
        Toast.makeText(this, "Sending document to $targetLabel…", Toast.LENGTH_SHORT).show()
        renderExecutor.execute {
            try {
                val sentName = CompanionSync.sendFileToDesktop(this, url, uri)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Opened \"$sentName\" on $targetLabel!", Toast.LENGTH_LONG).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Send to Desktop failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun setAnnotateMode(enabled: Boolean) {
        annotateMode = enabled
        if (enabled) {
            stopReadAloud()
            if (rotationDeg != 0 || cropMargins) {
                rotationDeg = 0
                cropMargins = false
                bitmapCache.clear()
                renderGen.incrementAndGet()
            }
            verticalRecycler.visibility = View.GONE
            singlePageView.visibility = View.VISIBLE
            renderSinglePage(pageIndex)
            inkOverlay.setCurrentPage(pageIndex)
            inkOverlay.visibility = View.VISIBLE
            bottomDock.visibility = View.GONE
            annotateBar.visibility = View.VISIBLE
            Toast.makeText(this, "Draw, highlight, pin notes, redact, or sign — then Save PDF.", Toast.LENGTH_SHORT).show()
        } else {
            inkOverlay.visibility = View.GONE
            annotateBar.visibility = View.GONE
            bottomDock.visibility = if (barsVisible) View.VISIBLE else View.GONE
            applyReadingModeUi()
        }
    }

    private fun showSearchSheet() {
        val doc = synchronized(docLock) { document } ?: return
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(dp(16), dp(14), dp(16), dp(18))
        }
        container.addView(TextView(this).apply {
            text = "Search Document"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, dp(10))
        })

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
        }
        val input = EditText(this).apply {
            hint = "Find words or phrases…"
            setHintTextColor(Color.parseColor("#6B7280"))
            setTextColor(Color.WHITE)
            textSize = 14f
            isSingleLine = true
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            background = pillBg("#0E1117", dp(10).toFloat(), strokeColor = "#2E3646")
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, dp(8), 0)
            }
        }
        val goBtn = TextView(this).apply {
            text = "Search"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = pillBg("#EA4335", dp(10).toFloat())
            setPadding(dp(14), dp(11), dp(14), dp(11))
        }
        bar.addView(input)
        bar.addView(goBtn)
        container.addView(bar)

        val statusView = TextView(this).apply {
            text = "100% offline full-text search"
            textSize = 12.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            setPadding(0, 0, 0, dp(8))
        }
        container.addView(statusView)

        val resultsList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.heightPixels * 0.45f).toInt()
            )
            addView(resultsList)
        }
        container.addView(scroll)

        var searchGen = 0
        fun runSearch() {
            val q = input.text.toString().trim()
            if (q.isEmpty() || isFinishing || isDestroyed || renderExecutor.isShutdown) return
            val myGen = ++searchGen
            statusView.text = "Searching $pageCount pages…"
            resultsList.removeAllViews()
            renderExecutor.execute {
                val hits = try {
                    doc.searchText(q, maxHits = 80)
                } catch (_: Exception) {
                    emptyList()
                }
                runOnUiThread {
                    if (isFinishing || isDestroyed || !sheet.isShowing || myGen != searchGen) return@runOnUiThread
                    val totalMatches = hits.sumOf { it.matchCount }
                    statusView.text = if (hits.isEmpty()) {
                        "No matches found for \"$q\"."
                    } else {
                        "$totalMatches match(es) across ${hits.size} page(s)"
                    }
                    resultsList.removeAllViews()
                    for (hit in hits) {
                        val card = LinearLayout(this).apply {
                            orientation = LinearLayout.VERTICAL
                            background = pillBg("#1E2532", dp(10).toFloat(), strokeColor = "#2B3344")
                            setPadding(dp(12), dp(10), dp(12), dp(10))
                            layoutParams = LinearLayout.LayoutParams(
                                LinearLayout.LayoutParams.MATCH_PARENT,
                                LinearLayout.LayoutParams.WRAP_CONTENT
                            ).apply { setMargins(0, dp(4), 0, dp(4)) }
                            setOnClickListener {
                                sheet.dismiss()
                                goToPage(hit.pageIndex)
                            }
                        }
                        card.addView(TextView(this).apply {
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
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
                                    )
                                    span.setSpan(
                                        ForegroundColorSpan(Color.WHITE),
                                        start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE
                                    )
                                }
                                p = lower.indexOf(ql, p + ql.length)
                            }
                        }
                        card.addView(TextView(this).apply {
                            text = span
                            textSize = 13f
                            setTextColor(Color.parseColor("#E5E7EB"))
                            setPadding(0, dp(4), 0, 0)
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

    private fun showTocSheet() {
        val doc = synchronized(docLock) { document } ?: return
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(dp(16), dp(14), dp(16), dp(18))
        }
        container.addView(TextView(this).apply {
            text = "Table of Contents"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, dp(10))
        })
        val listBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val loading = TextView(this).apply {
            text = "Loading outline…"
            textSize = 13.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            setPadding(0, dp(8), 0, dp(8))
        }
        listBox.addView(loading)
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.heightPixels * 0.52f).toInt()
            )
            addView(listBox)
        }
        container.addView(scroll)
        sheet.setContentView(container)
        sheet.show()

        renderExecutor.execute {
            val entries = try {
                doc.getTableOfContents()
            } catch (_: Exception) {
                emptyList()
            }
            runOnUiThread {
                if (!sheet.isShowing) return@runOnUiThread
                listBox.removeAllViews()
                if (entries.isEmpty()) {
                    listBox.addView(TextView(this).apply {
                        text = "This document has no embedded Table of Contents. Use Pages or Search to navigate."
                        textSize = 13.5f
                        setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                        setPadding(0, dp(10), 0, dp(10))
                    })
                    return@runOnUiThread
                }
                for (entry in entries) {
                    val row = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        background = pillBg("#1E2532", dp(10).toFloat())
                        setPadding(dp(12 + entry.level * 14), dp(10), dp(12), dp(10))
                        layoutParams = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT
                        ).apply { setMargins(0, dp(3), 0, dp(3)) }
                        setOnClickListener {
                            sheet.dismiss()
                            goToPage(entry.pageIndex)
                        }
                    }
                    row.addView(TextView(this).apply {
                        text = entry.title
                        textSize = if (entry.level == 0) 14f else 13f
                        setTypeface(null, if (entry.level == 0) Typeface.BOLD else Typeface.NORMAL)
                        setTextColor(if (entry.level == 0) Color.WHITE else Color.parseColor("#CBD5E1"))
                        maxLines = 2
                        ellipsize = TextUtils.TruncateAt.END
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    row.addView(TextView(this).apply {
                        text = "p.${entry.pageIndex + 1}"
                        textSize = 12f
                        setTextColor(Color.parseColor("#F87171"))
                        setPadding(dp(8), 0, 0, 0)
                    })
                    listBox.addView(row)
                }
            }
        }
    }

    private fun showPageTextSheet() {
        val doc = synchronized(docLock) { document } ?: return
        val curPage = pageIndex
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(dp(16), dp(14), dp(16), dp(18))
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, dp(10))
        }
        hdr.addView(TextView(this).apply {
            text = "Page ${curPage + 1} Text"
            setTextColor(Color.WHITE)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        var extracted = ""
        val copyBtn = makeMiniPill("Copy All") {
            if (extracted.isNotBlank()) {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("ZPDF Page ${curPage + 1}", extracted))
                Toast.makeText(this, "Copied page ${curPage + 1} text", Toast.LENGTH_SHORT).show()
            }
        }
        val shareBtn = makeMiniPill("Share") {
            if (extracted.isNotBlank()) {
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, extracted)
                }
                startActivity(Intent.createChooser(send, "Share Page Text"))
            }
        }
        hdr.addView(copyBtn)
        hdr.addView(shareBtn)
        container.addView(hdr)

        val textView = TextView(this).apply {
            text = "Extracting text…"
            textSize = 14f
            setTextColor(Color.parseColor("#E5E7EB"))
            setTextIsSelectable(true)
            setLineSpacing(4f, 1.25f)
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = pillBg("#0E1117", dp(12).toFloat(), strokeColor = "#262D3A")
        }
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.heightPixels * 0.52f).toInt()
            )
            addView(textView)
        }
        container.addView(scroll)
        sheet.setContentView(container)
        sheet.show()

        renderExecutor.execute {
            var txt = try {
                doc.extractPageText(curPage)
            } catch (_: Exception) {
                ""
            }
            var usedOcr = false
            if (txt.isBlank()) {
                runOnUiThread {
                    if (sheet.isShowing) {
                        textView.text = "No embedded text — running on-device OCR (100% offline)…"
                    }
                }
                try {
                    val bmp = synchronized(docLock) {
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
            runOnUiThread {
                if (!sheet.isShowing) return@runOnUiThread
                extracted = txt
                textView.text = when {
                    txt.isNotBlank() && usedOcr -> "[On-Device OCR]\n\n$txt"
                    txt.isNotBlank() -> txt
                    else -> "(No text detected on this page.)"
                }
            }
        }
    }

    private fun showThumbnailGridSheet() {
        if (pageCount <= 0) return
        val isPdf = synchronized(docLock) { document?.formatBadge == "PDF" }
        val ops = MutableList(pageCount) { PageOrganizeOp(it, 0) }
        var organizeMode = false

        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(12), dp(14), dp(12), dp(16))
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), 0, dp(6), dp(10))
        }
        val titleLbl = TextView(this).apply {
            text = "All Pages ($pageCount)"
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 16f
            setTypeface(null, Typeface.BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        lateinit var gridAdapter: ThumbnailGridAdapter
        lateinit var organizeBtn: TextView
        lateinit var saveOrgBtn: TextView

        saveOrgBtn = TextView(this).apply {
            text = "Save PDF"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(40)
            visibility = View.GONE
            background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(6), 0, 0, 0) }
            setOnClickListener {
                pendingOrganizeOps = ops.toList()
                sheet.dismiss()
                val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
                saveOrganizedLauncher.launch("${base}_organized.pdf")
            }
        }

        organizeBtn = makeMiniPill("Organize") {
            organizeMode = !organizeMode
            organizeBtn.text = if (organizeMode) "Cancel" else "Organize"
            saveOrgBtn.visibility = if (organizeMode) View.VISIBLE else View.GONE
            titleLbl.text = if (organizeMode) "Tap a page to edit (${ops.size})" else "All Pages ($pageCount)"
            if (!organizeMode) {
                ops.clear()
                for (i in 0 until pageCount) ops.add(PageOrganizeOp(i, 0))
            }
            gridAdapter.notifyDataSetChanged()
        }.apply {
            visibility = if (isPdf) View.VISIBLE else View.GONE
        }

        hdr.addView(titleLbl)
        hdr.addView(organizeBtn)
        hdr.addView(saveOrgBtn)
        container.addView(hdr)

        gridAdapter = ThumbnailGridAdapter(ops, isOrganizeMode = { organizeMode }) { pos ->
            if (!organizeMode) {
                sheet.dismiss()
                goToPage(ops[pos].sourcePageIndex)
            } else {
                val item = ops[pos]
                val actions = mutableListOf("Rotate 90° CW")
                if (pos > 0) actions.add("Move Left")
                if (pos < ops.size - 1) actions.add("Move Right")
                if (ops.size > 1) actions.add("Delete Page")
                AlertDialog.Builder(this@OfflinePdfActivity)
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

        val grid = RecyclerView(this).apply {
            layoutManager = GridLayoutManager(this@OfflinePdfActivity, 3)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                (resources.displayMetrics.heightPixels * 0.62f).toInt()
            )
            adapter = gridAdapter
            scrollToPosition(pageIndex)
        }
        container.addView(grid)
        sheet.setContentView(container)
        sheet.show()
    }

    private fun shareCurrentDocument() {
        val uri = currentDocUri ?: return
        try {
            val send = Intent(Intent.ACTION_SEND).apply {
                type = contentResolver.getType(uri) ?: "application/pdf"
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(send, "Share Document"))
        } catch (e: Exception) {
            Toast.makeText(this, "Cannot share file: ${e.message}", Toast.LENGTH_SHORT).show()
        }
    }

    private fun getBookmarks(): MutableSet<String> {
        val key = currentDocKey ?: return mutableSetOf()
        return HashSet(bookmarkPrefs().getStringSet(key, emptySet()) ?: emptySet())
    }

    private fun updateStarButton() {
        val marked = getBookmarks().contains(pageIndex.toString())
        starBtn.setImageResource(
            if (marked) R.drawable.ic_zpdf_star_filled else R.drawable.ic_zpdf_star_outline
        )
        starBtn.imageTintList = ColorStateList.valueOf(
            UiTokens.color(if (marked) UiTokens.ACCENT_AMBER else UiTokens.TEXT_PRIMARY)
        )
        starBtn.contentDescription = if (marked) "Remove bookmark on page ${pageIndex + 1}" else "Bookmark page ${pageIndex + 1}"
    }

    private fun toggleBookmark() {
        val key = currentDocKey ?: return
        if (pageCount <= 0) return
        val set = getBookmarks()
        val pStr = pageIndex.toString()
        val added = if (set.contains(pStr)) {
            set.remove(pStr); false
        } else {
            set.add(pStr); true
        }
        bookmarkPrefs().edit().putStringSet(key, set).apply()
        updateStarButton()
        Toast.makeText(
            this,
            if (added) "Bookmarked page ${pageIndex + 1}" else "Removed bookmark",
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun showBookmarksDialog() {
        val pages = getBookmarks().mapNotNull { it.toIntOrNull() }.sorted()
        if (pages.isEmpty()) {
            Toast.makeText(this, "No bookmarks yet — tap the star icon to save a page.", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = pages.map { "Page ${it + 1}" }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Bookmarks (${pages.size})")
            .setItems(labels) { _, which -> goToPage(pages[which]) }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun promptJumpPage() {
        if (pageCount <= 1) return
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText((pageIndex + 1).toString())
        }
        AlertDialog.Builder(this)
            .setTitle("Go to Page (1–$pageCount)")
            .setView(input)
            .setPositiveButton("Go") { _, _ ->
                val p = input.text.toString().trim().toIntOrNull()
                if (p != null && p in 1..pageCount) goToPage(p - 1)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // --- UI helper builders ---
    private fun sectionTitle(label: String): TextView = TextView(this).apply {
        text = label
        setTextColor(Color.parseColor("#9CA3AF"))
        textSize = 12f
        setTypeface(null, Typeface.BOLD)
        setPadding(0, dp(6), 0, dp(8))
    }

    private fun optionRow(
        items: List<Pair<String, Int>>,
        selected: Int,
        onPick: (Int) -> Unit
    ): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
            for ((label, value) in items) {
                addView(toggleChip(label, value == selected) { onPick(value) })
            }
        }
    }

    private fun toggleChip(label: String, active: Boolean, onClick: () -> Unit): TextView {
        return TextView(this).apply {
            text = label
            textSize = 13f
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            setTypeface(null, Typeface.BOLD)
            setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
            background = UiTokens.rippleBg(
                this@OfflinePdfActivity,
                if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                10,
                strokeHex = if (active) null else UiTokens.BORDER_SUBTLE
            )
            setPadding(dp(8), dp(10), dp(8), dp(10))
            isSelected = active
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(4), 0, dp(4), 0)
            }
            setOnClickListener { onClick() }
        }
    }

    private fun makeMiniPill(label: String, onClick: () -> Unit): TextView = TextView(this).apply {
        text = label
        textSize = 13f
        setTypeface(null, Typeface.BOLD)
        gravity = Gravity.CENTER
        minimumHeight = dp(44)
        setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
        background = UiTokens.rippleBg(this@OfflinePdfActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
        setPadding(dp(12), dp(8), dp(12), dp(8))
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { setMargins(dp(4), 0, dp(4), 0) }
        setOnClickListener { onClick() }
    }

    private fun pillBg(fillHex: String, radiusPx: Float, strokeColor: String? = null): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = radiusPx
            setColor(Color.parseColor(fillHex))
            if (strokeColor != null) setStroke(dp(1), Color.parseColor(strokeColor))
        }
    }

    private fun themeName(mode: Int): String = when (mode) {
        THEME_SEPIA -> "Sepia"
        THEME_NIGHT -> "Night"
        THEME_AMOLED -> "AMOLED"
        else -> "Light"
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    // --- Continuous Vertical Scroll Adapter ---
    private inner class VerticalPageAdapter : RecyclerView.Adapter<VerticalPageAdapter.PageVH>() {
        inner class PageVH(val frame: FrameLayout, val image: ImageView, val badge: TextView) :
            RecyclerView.ViewHolder(frame) {
            var boundPage = -1
        }

        override fun getItemCount(): Int = pageCount

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): PageVH {
            val frame = FrameLayout(parent.context).apply {
                layoutParams = RecyclerView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(dp(6), dp(5), dp(6), dp(5)) }
                setBackgroundColor(Color.parseColor("#1B202A"))
            }
            val img = ImageView(parent.context).apply {
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT
                )
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                minimumHeight = (resources.displayMetrics.widthPixels * 1.25f).toInt()
                setOnClickListener { toggleBars() }
            }
            val badge = TextView(parent.context).apply {
                textSize = 10.5f
                setTextColor(Color.parseColor("#D1D5DB"))
                background = pillBg("#B3111318", dp(6).toFloat())
                setPadding(dp(7), dp(2), dp(7), dp(2))
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    Gravity.BOTTOM or Gravity.END
                ).apply { setMargins(0, 0, dp(8), dp(8)) }
            }
            frame.addView(img)
            frame.addView(badge)
            return PageVH(frame, img, badge)
        }

        override fun onBindViewHolder(holder: PageVH, position: Int) {
            holder.boundPage = position
            holder.badge.text = "${position + 1}"
            holder.image.colorFilter = currentColorFilter()

            val targetW = defaultPageWidthPx()
            val widthBucket = (targetW / 120) * 120
            val k = bitmapCache.key(position, widthBucket, cropMargins, rotationDeg)
            val cached = bitmapCache.get(k)
            if (cached != null) {
                holder.image.setImageBitmap(cached)
                return
            }
            holder.image.setImageDrawable(null)
            val gen = renderGen.get()
            renderExecutor.execute {
                if (gen != renderGen.get()) return@execute
                val bmp = synchronized(docLock) {
                    document?.renderPage(position, targetW, cropMargins = cropMargins, rotationDeg = rotationDeg)
                } ?: return@execute
                bitmapCache.put(k, bmp)
                runOnUiThread {
                    if (!isFinishing && !isDestroyed && gen == renderGen.get() && holder.boundPage == position) {
                        holder.image.setImageBitmap(bmp)
                        holder.image.colorFilter = currentColorFilter()
                    }
                }
            }
        }
    }

    // --- 3-Column Thumbnail Grid & Page Organizer Adapter ---
    private inner class ThumbnailGridAdapter(
        val ops: List<PageOrganizeOp>,
        val isOrganizeMode: () -> Boolean,
        val onSelect: (Int) -> Unit,
    ) : RecyclerView.Adapter<ThumbnailGridAdapter.ThumbVH>() {
        inner class ThumbVH(val card: LinearLayout, val img: ImageView, val lbl: TextView) :
            RecyclerView.ViewHolder(card) {
            var boundPage = -1
        }

        override fun getItemCount(): Int = ops.size

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ThumbVH {
            val card = LinearLayout(parent.context).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                setPadding(dp(4), dp(4), dp(4), dp(6))
                layoutParams = RecyclerView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(dp(4), dp(4), dp(4), dp(4)) }
            }
            val img = ImageView(parent.context).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    dp(140)
                )
                scaleType = ImageView.ScaleType.FIT_CENTER
                setBackgroundColor(Color.parseColor("#0E1117"))
            }
            val lbl = TextView(parent.context).apply {
                textSize = 11.5f
                setTextColor(Color.parseColor("#D1D5DB"))
                gravity = Gravity.CENTER
                setPadding(0, dp(4), 0, 0)
            }
            card.addView(img)
            card.addView(lbl)
            return ThumbVH(card, img, lbl)
        }

        override fun onBindViewHolder(holder: ThumbVH, position: Int) {
            val op = ops[position]
            val srcPage = op.sourcePageIndex
            val totalRot = (rotationDeg + op.extraRotationDeg) % 360
            holder.boundPage = position
            val isCurrent = (!isOrganizeMode() && srcPage == pageIndex)
            holder.card.background = pillBg(
                "#1F2633",
                dp(10).toFloat(),
                strokeColor = when {
                    isOrganizeMode() -> "#38BDF8"
                    isCurrent -> "#EA4335"
                    else -> "#2B3344"
                }
            )
            holder.lbl.text = if (op.extraRotationDeg != 0) {
                "Page ${position + 1} (${op.extraRotationDeg}°)"
            } else {
                "Page ${position + 1}"
            }
            holder.lbl.setTextColor(
                when {
                    isOrganizeMode() -> Color.parseColor("#38BDF8")
                    isCurrent -> Color.parseColor("#F87171")
                    else -> Color.parseColor("#D1D5DB")
                }
            )
            holder.card.setOnClickListener { onSelect(position) }

            val thumbKey = bitmapCache.key(srcPage, 240, crop = false, rot = totalRot)
            val cached = bitmapCache.get(thumbKey)
            if (cached != null) {
                holder.img.setImageBitmap(cached)
                return
            }
            holder.img.setImageDrawable(null)
            val gen = renderGen.get()
            renderExecutor.execute {
                if (gen != renderGen.get()) return@execute
                val bmp = synchronized(docLock) {
                    document?.renderPage(srcPage, 240, cropMargins = false, rotationDeg = totalRot)
                } ?: return@execute
                bitmapCache.put(thumbKey, bmp)
                runOnUiThread {
                    if (!isFinishing && !isDestroyed && gen == renderGen.get() && holder.boundPage == position) {
                        holder.img.setImageBitmap(bmp)
                    }
                }
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        stopReadAloud()
        try { ttsEngine?.shutdown() } catch (_: Exception) {}
        ttsEngine = null
        renderGen.incrementAndGet()
        renderExecutor.execute {
            synchronized(docLock) {
                try { document?.close() } catch (_: Exception) {}
                document = null
            }
            bitmapCache.clear()
        }
        renderExecutor.shutdown()
    }

    companion object {
        const val EXTRA_PDF_URI = "zpdf_offline_pdf_uri"
        const val MODE_VERTICAL = 0
        const val MODE_FLIP_LTR = 1
        const val MODE_MANGA_RTL = 2

        const val THEME_LIGHT = 0
        const val THEME_SEPIA = 1
        const val THEME_NIGHT = 2
        const val THEME_AMOLED = 3

        val SUPPORTED_MIMES = arrayOf(
            "application/pdf",
            "application/epub+zip",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.comicbook+zip",
            "application/x-cbz",
            "application/zip",
            "image/*",
            "text/plain",
            "text/markdown",
            "application/json",
        )

        fun launch(context: Context, uri: Uri? = null) {
            val i = Intent(context, OfflinePdfActivity::class.java)
            if (uri != null) i.putExtra(EXTRA_PDF_URI, uri.toString())
            context.startActivity(i)
        }
    }
}

/**
 * Pro pinch-to-zoom, clamped pan, smart double-tap (1x <-> 2.5x at tap point),
 * high-DPI zoom callback, center-tap fullscreen toggle, and swipe-to-turn ImageView.
 */
private class ZoomPdfImageView(context: Context) : ImageView(context) {
    var onSwipePage: ((Int) -> Unit)? = null
    var onCenterTap: (() -> Unit)? = null
    var onZoomSettled: ((Float) -> Unit)? = null

    private val imgMatrix = Matrix()
    private val matVals = FloatArray(9)
    private var baseScale = 1f
    private var currentScale = 1f
    private var lastX = 0f
    private var lastY = 0f
    private var dragging = false
    private var currentBitmap: Bitmap? = null

    private val scaleDetector = ScaleGestureDetector(
        context,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                val next = (currentScale * detector.scaleFactor).coerceIn(1f, 5f)
                val applied = next / currentScale
                currentScale = next
                imgMatrix.postScale(applied, applied, detector.focusX, detector.focusY)
                clampTranslation()
                imageMatrix = imgMatrix
                return true
            }

            override fun onScaleEnd(detector: ScaleGestureDetector) {
                onZoomSettled?.invoke(currentScale)
            }
        }
    )

    private val gestureDetector = GestureDetector(
        context,
        object : GestureDetector.SimpleOnGestureListener() {
            override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
                onCenterTap?.invoke()
                return true
            }

            override fun onDoubleTap(e: MotionEvent): Boolean {
                if (currentScale > 1.15f) {
                    fitToView()
                } else {
                    val target = 2.5f
                    val applied = target / currentScale
                    currentScale = target
                    imgMatrix.postScale(applied, applied, e.x, e.y)
                    clampTranslation()
                    imageMatrix = imgMatrix
                    onZoomSettled?.invoke(currentScale)
                }
                return true
            }

            override fun onFling(
                e1: MotionEvent?,
                e2: MotionEvent,
                velocityX: Float,
                velocityY: Float
            ): Boolean {
                if (e1 == null || currentScale > 1.05f) return false
                val dx = e2.x - e1.x
                val dy = e2.y - e1.y
                if (abs(dx) > 90f && abs(dx) > abs(dy) * 1.4f && abs(velocityX) > 220f) {
                    onSwipePage?.invoke(if (dx < 0f) 1 else -1)
                    return true
                }
                return false
            }
        }
    )

    init {
        scaleType = ScaleType.MATRIX
    }

    fun setPageBitmap(bmp: Bitmap, resetZoom: Boolean = true) {
        val prevScale = currentScale
        val prevBmp = currentBitmap
        var normCx = 0.5f
        var normCy = 0.5f
        var hadPan = false
        if (!resetZoom && prevScale > 1.05f && prevBmp != null && prevBmp.width > 0 && prevBmp.height > 0 && width > 0 && height > 0) {
            val inv = Matrix()
            if (imgMatrix.invert(inv)) {
                val centerPt = floatArrayOf(width / 2f, height / 2f)
                inv.mapPoints(centerPt)
                normCx = (centerPt[0] / prevBmp.width.toFloat()).coerceIn(0f, 1f)
                normCy = (centerPt[1] / prevBmp.height.toFloat()).coerceIn(0f, 1f)
                hadPan = true
            }
        }
        currentBitmap = bmp
        setImageBitmap(bmp)
        if (resetZoom || prevScale <= 1.05f) {
            fitToView()
        } else {
            // Preserve current zoom ratio AND exact pan offset when swapping in a higher-DPI bitmap
            fitToView()
            val applied = prevScale.coerceIn(1f, 5f)
            currentScale = applied
            imgMatrix.postScale(applied, applied, width / 2f, height / 2f)
            if (hadPan && bmp.width > 0 && bmp.height > 0) {
                val targetPt = floatArrayOf(normCx * bmp.width.toFloat(), normCy * bmp.height.toFloat())
                imgMatrix.mapPoints(targetPt)
                imgMatrix.postTranslate(width / 2f - targetPt[0], height / 2f - targetPt[1])
            }
            clampTranslation()
            imageMatrix = imgMatrix
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        fitToView()
    }

    fun getDisplayedPageRect(): RectF? {
        val bmp = currentBitmap ?: return null
        if (bmp.width <= 0 || bmp.height <= 0) return null
        val r = RectF(0f, 0f, bmp.width.toFloat(), bmp.height.toFloat())
        imgMatrix.mapRect(r)
        return r
    }

    private fun fitToView() {
        val bmp = currentBitmap ?: return
        if (width <= 0 || height <= 0 || bmp.width <= 0 || bmp.height <= 0) return
        baseScale = min(width.toFloat() / bmp.width.toFloat(), height.toFloat() / bmp.height.toFloat())
        val dx = (width - bmp.width * baseScale) / 2f
        val dy = (height - bmp.height * baseScale) / 2f
        imgMatrix.reset()
        imgMatrix.postScale(baseScale, baseScale)
        imgMatrix.postTranslate(dx, dy)
        currentScale = 1f
        imageMatrix = imgMatrix
    }

    private fun clampTranslation() {
        val bmp = currentBitmap ?: return
        if (width <= 0 || height <= 0) return
        imgMatrix.getValues(matVals)
        val sx = matVals[Matrix.MSCALE_X]
        val tx = matVals[Matrix.MTRANS_X]
        val ty = matVals[Matrix.MTRANS_Y]
        val contentW = bmp.width * sx
        val contentH = bmp.height * sx

        val newTx = if (contentW <= width) {
            (width - contentW) / 2f
        } else {
            tx.coerceIn(width - contentW, 0f)
        }
        val newTy = if (contentH <= height) {
            (height - contentH) / 2f
        } else {
            ty.coerceIn(height - contentH, 0f)
        }
        imgMatrix.postTranslate(newTx - tx, newTy - ty)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)
        gestureDetector.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                lastX = event.x
                lastY = event.y
                dragging = true
            }
            MotionEvent.ACTION_MOVE -> {
                if (dragging && !scaleDetector.isInProgress && currentScale > 1.01f) {
                    imgMatrix.postTranslate(event.x - lastX, event.y - lastY)
                    clampTranslation()
                    imageMatrix = imgMatrix
                }
                lastX = event.x
                lastY = event.y
            }
            MotionEvent.ACTION_POINTER_UP -> {
                val liftedIdx = event.actionIndex
                val remainIdx = if (liftedIdx == 0) 1 else 0
                if (remainIdx < event.pointerCount) {
                    lastX = event.getX(remainIdx)
                    lastY = event.getY(remainIdx)
                } else {
                    dragging = false
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> dragging = false
        }
        return true
    }
}
