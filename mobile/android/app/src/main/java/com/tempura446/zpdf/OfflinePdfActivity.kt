// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.print.PrintAttributes
import android.print.PrintManager
import android.text.InputType
import android.text.TextUtils
import android.view.ContextThemeWrapper
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.os.LocaleListCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import java.io.File
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.max
import kotlin.math.min

/**
 * ZPDF Pro Native Offline Reader 3.0.
 *
 * - Continuous Vertical Scroll mode (default) + Single-Page LTR + Manga RTL flip mode
 * - Multi-page LruCache + deduplicated background neighbor prefetch (+1, +2, -1)
 * - Smart double-tap zoom (1x <-> 2.5x at tap point), clamped pan, and high-DPI zoom re-render
 * - Light / Sepia / Night / AMOLED themes, Auto-Crop white margins, Rotate 90°, Keep Screen On
 * - Tap-center Immersive Fullscreen, 3-column Thumbnail Grid Jump Sheet, persistent bookmarks & resume
 * - Native Android Print support + PDF/CBZ/Images/Text/EPUB/DOCX 100% offline
 */
class OfflinePdfActivity : AppCompatActivity(), ReaderSheetsHost {

    private lateinit var rootFrame: FrameLayout
    private lateinit var verticalRecycler: RecyclerView
    private lateinit var singlePageView: ZoomPdfImageView
    override lateinit var inkOverlay: InkOverlayView
    private lateinit var annotateBar: LinearLayout
    private lateinit var ttsBar: LinearLayout
    private lateinit var ttsController: ReaderTtsController
    private lateinit var topBar: LinearLayout
    private lateinit var bottomDock: LinearLayout
    private lateinit var titleView: TextView
    private lateinit var formatBadgeView: TextView
    private lateinit var pageLabel: TextView
    private lateinit var themePill: TextView
    private lateinit var starBtn: ImageButton
    private lateinit var pageSeek: SeekBar

    override val activity: Activity get() = this
    override val renderExecutor = Executors.newFixedThreadPool(2)
    private val progressExecutor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    override val docLock = Any()
    override var document: OfflineDocument? = null
    override val bitmapCache = PageBitmapCache()
    override val renderGen = AtomicInteger(0)
    private val inFlightPrefetch = ConcurrentHashMap.newKeySet<String>()
    private var pendingProgressRunnable: Runnable? = null

    override var currentDocUri: Uri? = null
    private var currentDocKey: String? = null
    override var currentPassword: String? = null
    override var pageIndex = 0
    override var pageCount = 0

    // Offline Page Organizer state
    private var pendingOrganizeOps: List<PageOrganizeOp>? = null

    // Reading preferences
    private var readingMode = MODE_VERTICAL // 0=Vertical, 1=Flip LTR, 2=Manga RTL
    private var themeMode = THEME_LIGHT     // 0=Light, 1=Sepia, 2=Night, 3=AMOLED
    override var cropMargins = false
    override var rotationDeg = 0
    private var keepScreenOn = false
    private var barsVisible = true
    private var annotateMode = false
    private var resumeAnnotating = false  // (after Android closed and reopened this screen)
    private var userScrubbing = false
    override var skin: Context = this
        private set
    private val ui get() = UiTokens.of(skin)
    private var builtLook = ""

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
                if (redactions.isNotEmpty()) getString(R.string.saving) else getString(R.string.saving),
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
                        Toast.makeText(this, resources.getQuantityString(R.plurals.marks_saved, count, count) + stillProtected(pw), Toast.LENGTH_LONG).show()
                        openDocumentUri(destUri, pw)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
            Toast.makeText(this, getString(R.string.picture_saving, targetPage + 1), Toast.LENGTH_SHORT).show()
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
                        Toast.makeText(this, getString(R.string.picture_saved, targetPage + 1, w, h), Toast.LENGTH_LONG).show()
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.picture_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
            Toast.makeText(this, getString(R.string.saving), Toast.LENGTH_SHORT).show()
            renderExecutor.execute {
                try {
                    val count = MobilePdfTools.organizePages(this, srcUri, destUri, ops, pw)
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, resources.getQuantityString(R.plurals.organized, count, count) + stillProtected(pw), Toast.LENGTH_LONG).show()
                        openDocumentUri(destUri, pw)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
            Toast.makeText(this, getString(R.string.saving), Toast.LENGTH_SHORT).show()
            renderExecutor.execute {
                try {
                    val count = MobilePdfTools.fillFormFields(this, srcUri, destUri, vals, flatten, pw)
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(
                            this,
                            resources.getQuantityString(R.plurals.form_saved, count, count) + stillProtected(pw),
                            Toast.LENGTH_LONG
                        ).show()
                        openDocumentUri(destUri, pw)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        val prefs = readerPrefs()
        themeMode = prefs.getInt("theme_mode", THEME_LIGHT)
        super.onCreate(savedInstanceState)

        readingMode = prefs.getInt("reading_mode", MODE_VERTICAL)
        cropMargins = prefs.getBoolean("crop_margins", false)
        keepScreenOn = prefs.getBoolean("keep_screen_on", false)
        applyKeepScreenOn()

        rootFrame = FrameLayout(skin).apply {
            setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
        }

        // 1. Continuous Vertical Scroll Surface
        verticalLayoutManager = LinearLayoutManager(this, LinearLayoutManager.VERTICAL, false)
        verticalRecycler = RecyclerView(skin).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            layoutManager = verticalLayoutManager
            setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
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
            setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
            onSwipePage = { delta ->
                val step = if (readingMode == MODE_MANGA_RTL) -delta else delta
                goToPage(pageIndex + step)
            }
            onCenterTap = { toggleBars() }
            onZoomSettled = { scale ->
                if (scale > 1.35f && pageCount > 0) {
                    val maxHeapMb = Runtime.getRuntime().maxMemory() / (1024L * 1024L)
                    val maxHiW = if (maxHeapMb <= 256L) 2400 else 3200
                    val hiW = min(maxHiW, (resources.displayMetrics.widthPixels * scale).toInt())
                    if (hiW > defaultPageWidthPx()) {
                        renderSinglePage(pageIndex, targetW = hiW, resetZoom = false)
                    }
                }
            }
        }

        // 3. Interactive Freehand Ink / Highlighter / Signature / Text Stamp Overlay
        inkOverlay = InkOverlayView(skin).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            visibility = View.GONE
            pageRectProvider = { singlePageView.getDisplayedPageRect() }
            onRequestTextStamp = { nx, ny -> promptTextStamp(nx, ny) }
            onRequestStickyNote = { nx, ny -> promptStickyNote(nx, ny) }
        }
        ttsController = ReaderTtsController(
            activity = this,
            skin = { skin },
            renderExecutor = renderExecutor,
            docLock = docLock,
            getDocument = { document },
            getPageIndex = { pageIndex },
            getPageCount = { pageCount },
            goToPage = { p -> goToPage(p) },
            dp = { v -> dp(v) },
            makeMiniPill = { label, onClick -> makeMiniPill(label, onClick) },
        )

        rootFrame.addView(verticalRecycler)
        rootFrame.addView(singlePageView)
        rootFrame.addView(inkOverlay)
        buildBars()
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

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = leave()
        })
        restoreUnsaved(savedInstanceState)

        val uriStr = savedInstanceState?.getString(STATE_URI) ?: intent?.getStringExtra(EXTRA_PDF_URI)
        if (!uriStr.isNullOrBlank()) {
            openDocumentUri(Uri.parse(uriStr))
        } else if (intent?.data != null) {
            openDocumentUri(intent.data!!)
        } else {
            openDocLauncher.launch(SUPPORTED_MIMES)
        }
    }

    /** The bars around the page, in the colours and the language of now. */
    private fun buildBars() {
        skin = makeSkin()
        builtLook = UiTokens.builtFor(skin)
        UiTokens.paintSystemBars(this, ui)

        // 1. Top Floating Translucent Header Bar (48dp vector icon touch targets, zero emojis)
        topBar = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.shapeBg(skin, ui.SURFACE_FLOATING, 0, ui.BORDER_SUBTLE)
            setPadding(dp(6), dp(8), dp(6), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
            )
        }
        val backBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_back, getString(R.string.back_to_library), fillHex = ui.SURFACE_CARD
        ) { leave() }
        val titleCol = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(6), 0, dp(6), 0)
            }
        }
        formatBadgeView = TextView(skin).apply {
            text = "PDF"
            textSize = 10.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = UiTokens.shapeBg(skin, UiTokens.BRAND_PRIMARY, 6)
            setPadding(dp(6), dp(2), dp(6), dp(2))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, dp(8), 0) }
        }
        titleView = TextView(skin).apply {
            text = "ZPDF"
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 15.5f
            setTypeface(null, Typeface.BOLD)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        if (resources.configuration.screenWidthDp < 400) formatBadgeView.visibility = View.GONE  // the title needs the room
        titleCol.addView(formatBadgeView)
        titleCol.addView(titleView)

        val searchBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_search, getString(R.string.search_in_file), fillHex = ui.SURFACE_CARD
        ) { showSearchSheet() }
        val gridBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_grid, getString(R.string.pages_say), fillHex = ui.SURFACE_CARD
        ) { showThumbnailGridSheet() }.apply {
            setOnLongClickListener {
                showTocSheet()
                true
            }
        }
        starBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_star_outline, getString(R.string.bookmark_page), fillHex = ui.SURFACE_CARD
        ) { toggleBookmark() }.apply {
            setOnLongClickListener {
                showBookmarksDialog()
                true
            }
        }
        val settingsBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_settings, getString(R.string.reader_settings), fillHex = ui.SURFACE_CARD
        ) { showSettingsSheet() }

        topBar.addView(backBtn)
        topBar.addView(titleCol)
        topBar.addView(searchBtn)
        topBar.addView(gridBtn)
        topBar.addView(starBtn)
        topBar.addView(settingsBtn)

        // 2. Bottom Floating Scrubber & Theme Dock
        bottomDock = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            background = UiTokens.shapeBg(skin, ui.SURFACE_FLOATING, 18, ui.BORDER_SUBTLE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            ).apply {
                setMargins(dp(12), 0, dp(12), dp(12))
            }
        }

        pageSeek = SeekBar(skin).apply {
            max = 0
            contentDescription = getString(R.string.page_slider)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                    if (fromUser && pageCount > 0) {
                        showPageNumber(progress)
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

        val dockRow = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(2), 0, 0)
        }
        val prevBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_chevron_left, getString(R.string.previous_page), sizeDp = 44, iconPaddingDp = 10
        ) {
            val step = if (readingMode == MODE_MANGA_RTL) 1 else -1
            goToPage(pageIndex + step)
        }
        pageLabel = TextView(skin).apply {
            text = getString(R.string.opening)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            contentDescription = getString(R.string.go_to_page)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { promptJumpPage() }
        }
        themePill = makeMiniPill(themeName(themeMode)) {
            themeMode = (themeMode + 1) % 4
            readerPrefs().edit().putInt("theme_mode", themeMode).apply()
            applyReadingTheme()
        }
        val nextBtn = UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_chevron_right, getString(R.string.next_page), sizeDp = 44, iconPaddingDp = 10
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

        annotateBar = buildAnnotateBar()
        ttsBar = ttsController.buildTtsBar()
        for (bar in listOf(topBar, bottomDock, annotateBar, ttsBar)) rootFrame.addView(bar)
    }

    /** Day or night began, or the language changed: only the bars are new, the document and all marks stay. */
    private fun refreshLook() {
        if (builtLook.isEmpty() || builtLook == UiTokens.builtFor(makeSkin())) return
        val title = titleView.text
        val badge = formatBadgeView.text
        val label = pageLabel.text
        for (bar in listOf(topBar, bottomDock, annotateBar, ttsBar)) rootFrame.removeView(bar)
        buildBars()
        titleView.text = title
        formatBadgeView.text = badge
        pageLabel.text = label
        topBar.visibility = if (barsVisible) View.VISIBLE else View.GONE
        bottomDock.visibility = if (barsVisible && !annotateMode) View.VISIBLE else View.GONE
        annotateBar.visibility = if (annotateMode) View.VISIBLE else View.GONE
        if (pageCount > 0) {
            pageSeek.max = pageCount - 1
            pageSeek.progress = pageIndex
            showPageNumber(pageIndex)
            updateStarButton()
        }
        ViewCompat.requestApplyInsets(rootFrame)
        applyReadingTheme()
    }

    override fun onNightModeChanged(mode: Int) = refreshLook()

    override fun onLocalesChanged(locales: LocaleListCompat) = refreshLook()

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        refreshLook()
    }

    override fun onStart() {
        super.onStart()
        refreshLook()
    }

    /** Close the document, but not over marks that aren't in a PDF yet. */
    private fun leave() {
        if (!inkOverlay.hasAnyStrokes()) {
            if (annotateMode) setAnnotateMode(false) else finish()
            return
        }
        MaterialAlertDialogBuilder(skin)
            .setTitle(getString(R.string.marks_title))
            .setMessage(getString(R.string.marks_unsaved))
            .setPositiveButton(getString(R.string.save_pdf)) { _, _ -> saveMarks() }
            .setNeutralButton(getString(R.string.keep_working), null)
            .setNegativeButton(getString(R.string.throw_away)) { _, _ ->
                inkOverlay.clearAll()
                finish()
            }
            .show()
    }

    private fun stillProtected(password: String?) =
        if (password.isNullOrEmpty()) "" else " " + getString(R.string.same_password)

    private fun saveMarks() {
        val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
        saveAnnotatedLauncher.launch("${base}_signed.pdf")
    }

    private fun unsavedMarksFile() = File(cacheDir, "unsaved_marks.json")

    /** Android may close the app while another one (the file picker) is in front. */
    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        currentDocUri?.let { outState.putString(STATE_URI, it.toString()) }
        if (inkOverlay.hasAnyStrokes()) {
            // (in a file: many strokes are too much for the state itself)
            try {
                unsavedMarksFile().writeText(inkOverlay.marks().toJson())
                outState.putBoolean(STATE_MARKS, true)
                outState.putBoolean(STATE_ANNOTATING, annotateMode)
            } catch (_: IOException) {
            }
        }
        pendingOrganizeOps?.let { ops ->
            outState.putIntArray(STATE_ORGANIZE, ops.flatMap { listOf(it.sourcePageIndex, it.extraRotationDeg) }.toIntArray())
        }
        pendingFormValues?.let { values ->
            outState.putStringArray(STATE_FORM, values.flatMap { listOf(it.key, it.value) }.toTypedArray())
            outState.putBoolean(STATE_FLATTEN, pendingFormFlatten)
        }
    }

    private fun restoreUnsaved(state: Bundle?) {
        if (state?.getBoolean(STATE_MARKS) == true) {
            val marks = try { InkMarks.fromJson(unsavedMarksFile().readText()) } catch (_: IOException) { null }
            if (marks != null) {
                inkOverlay.restore(marks)
                resumeAnnotating = state.getBoolean(STATE_ANNOTATING)
            }
        }
        unsavedMarksFile().delete()
        pendingOrganizeOps = state?.getIntArray(STATE_ORGANIZE)?.toList()?.chunked(2)?.map { (page, turn) -> PageOrganizeOp(page, turn) }
        pendingFormValues = state?.getStringArray(STATE_FORM)?.toList()?.chunked(2)?.associate { (name, value) -> name to value }
        pendingFormFlatten = state?.getBoolean(STATE_FLATTEN) == true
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
        pageLabel.text = if (password != null) getString(R.string.unlocking) else getString(R.string.opening)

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
                inFlightPrefetch.clear()
                renderGen.incrementAndGet()

                RecentDocsStore.recordOpen(
                    this,
                    uri = uri.toString(),
                    title = opened.title,
                    format = opened.formatBadge,
                    currentPage = startIdx,
                    totalPages = opened.pageCount,
                )

                val gen = renderGen.get()
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageCount = opened.pageCount
                    pageIndex = startIdx
                    titleView.text = opened.title
                    formatBadgeView.text = opened.formatBadge
                    pageSeek.max = max(0, pageCount - 1)
                    verticalAdapter = VerticalPageAdapter(this)
                    verticalRecycler.adapter = verticalAdapter
                    applyReadingModeUi()
                    goToPage(startIdx)
                    if (resumeAnnotating) setAnnotateMode(true)
                    resumeAnnotating = false
                }

                // Defer cover thumbnail generation so initial page paints immediately
                if (opened.pageCount > 0 && !renderExecutor.isShutdown) {
                    renderExecutor.execute {
                        if (gen != renderGen.get() || isFinishing || isDestroyed) return@execute
                        val cover = synchronized(docLock) {
                            if (gen != renderGen.get()) null
                            else document?.renderPage(0, 260, cropMargins = false, rotationDeg = 0)
                        }
                        if (cover != null) {
                            RecentDocsStore.saveThumbnail(this, uri.toString(), cover)
                            cover.recycle()
                        }
                    }
                }
            } catch (pw: PdfPasswordRequiredException) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageLabel.text = getString(R.string.password_needed)
                    promptPdfPassword(uri, pw.wrongPassword)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    pageLabel.text = getString(R.string.open_failed_short)
                    Toast.makeText(this, getString(R.string.open_failed, e.said(this)), Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun promptPdfPassword(uri: Uri, wrongPassword: Boolean) {
        val input = EditText(skin).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = getString(R.string.password)
        }
        MaterialAlertDialogBuilder(skin)
            .setTitle(if (wrongPassword) getString(R.string.password_wrong) else getString(R.string.password_needed))
            .setMessage(
                if (wrongPassword) getString(R.string.password_again)
                else getString(R.string.password_enter)
            )
            .setView(UiTokens.inQuestion(input))
            .setCancelable(false)
            .setPositiveButton(getString(R.string.unlock)) { _, _ ->
                val entered = input.text.toString()
                if (entered.isNotEmpty()) {
                    openDocumentUri(uri, entered)
                } else {
                    promptPdfPassword(uri, wrongPassword = true)
                }
            }
            .setNegativeButton(getString(R.string.cancel)) { _, _ ->
                if (document == null) finish()
            }
            .show()
    }

    override fun goToPage(targetIndex: Int) {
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
            scheduleProgressUpdate(key, clamped, pageCount)
        }
        if (!userScrubbing) pageSeek.progress = clamped
        showPageNumber(clamped)
        updateStarButton()
        if (scrollVertical && readingMode == MODE_VERTICAL) {
            verticalLayoutManager?.scrollToPositionWithOffset(clamped, dp(8))
        }
    }

    private fun showPageNumber(page: Int) {
        pageLabel.text = getString(R.string.page_n_of, page + 1, pageCount)
    }

    private fun scheduleProgressUpdate(key: String, page: Int, total: Int) {
        pendingProgressRunnable?.let { mainHandler.removeCallbacks(it) }
        val r = Runnable {
            pendingProgressRunnable = null
            if (!progressExecutor.isShutdown) {
                progressExecutor.execute {
                    RecentDocsStore.updateProgress(this, key, page, total)
                }
            }
        }
        pendingProgressRunnable = r
        mainHandler.postDelayed(r, 300L)
    }

    private fun flushProgressUpdate() {
        val pending = pendingProgressRunnable ?: return
        mainHandler.removeCallbacks(pending)
        pendingProgressRunnable = null
        val key = currentDocKey ?: return
        val p = pageIndex
        val t = pageCount
        if (t > 0 && !progressExecutor.isShutdown) {
            progressExecutor.execute {
                RecentDocsStore.updateProgress(this, key, p, t)
            }
        }
    }

    override fun defaultPageWidthPx(): Int {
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
        if (isFinishing || isDestroyed || renderExecutor.isShutdown) return
        val gen = renderGen.get()
        val targetW = defaultPageWidthPx()
        val widthBucket = (targetW / 120) * 120
        for (delta in intArrayOf(1, 2, -1)) {
            val idx = centerIdx + delta
            if (idx !in 0 until pageCount) continue
            val k = bitmapCache.key(idx, widthBucket, cropMargins, rotationDeg)
            if (bitmapCache.get(k) != null) continue
            val flightKey = "$gen:$k"
            if (!inFlightPrefetch.add(flightKey)) continue
            renderExecutor.execute {
                try {
                    if (gen != renderGen.get() || kotlin.math.abs(idx - pageIndex) > 3) return@execute
                    if (bitmapCache.get(k) != null) return@execute
                    val bmp = synchronized(docLock) {
                        if (gen != renderGen.get()) null
                        else document?.renderPage(idx, targetW, cropMargins = cropMargins, rotationDeg = rotationDeg)
                    }
                    if (bmp != null) bitmapCache.put(k, bmp)
                } finally {
                    inFlightPrefetch.remove(flightKey)
                }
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

    override fun currentColorFilter(): ColorMatrixColorFilter? = when (themeMode) {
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

    /**
     * What bars, sheets and questions are built with. Around a dark page they are dark, whatever the app is:
     * a context of its own, because screens may share their resources and the library would turn dark too.
     */
    private fun makeSkin(): Context {
        val darkPage = themeMode == THEME_NIGHT || themeMode == THEME_AMOLED
        if (!darkPage || UiTokens.of(this).dark) return this
        val dark = Configuration().apply {
            fontScale = 0f  // (0: as it is)
            uiMode = Configuration.UI_MODE_NIGHT_YES
            setLocales(this@OfflinePdfActivity.resources.configuration.locales)
        }
        return ContextThemeWrapper(this, R.style.Theme_ZPDF).apply { applyOverrideConfiguration(dark) }
    }

    private fun applyReadingTheme() {
        refreshLook()
        val bg = when (themeMode) {
            THEME_AMOLED -> Color.BLACK
            THEME_NIGHT -> UiTokens.color(ui.BG_CANVAS)
            THEME_SEPIA -> UiTokens.color(ui.BG_READER_SEPIA)
            else -> UiTokens.color(ui.BG_READER)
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

    override fun toggleBars() {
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
        val sheet = BottomSheetDialog(skin)
        val container = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(ui.SURFACE_CARD))
            setPadding(dp(14), dp(16), dp(14), dp(24))
        }

        // Drag handle
        container.addView(View(skin).apply {
            background = UiTokens.shapeBg(skin, ui.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(16))
            }
        })

        container.addView(sectionTitle(getString(R.string.reading_mode)))
        container.addView(
            optionRow(
                listOf(getString(R.string.mode_scroll) to MODE_VERTICAL, getString(R.string.mode_flip) to MODE_FLIP_LTR, getString(R.string.mode_manga) to MODE_MANGA_RTL),
                selected = readingMode
            ) { chosen ->
                readingMode = chosen
                readerPrefs().edit().putInt("reading_mode", chosen).apply()
                applyReadingModeUi()
                sheet.dismiss()
            }
        )

        container.addView(sectionTitle(getString(R.string.reading_theme)))
        container.addView(
            optionRow(
                listOf(getString(R.string.light) to THEME_LIGHT, getString(R.string.sepia) to THEME_SEPIA, getString(R.string.night) to THEME_NIGHT, getString(R.string.black) to THEME_AMOLED),
                selected = themeMode
            ) { chosen ->
                themeMode = chosen
                readerPrefs().edit().putInt("theme_mode", chosen).apply()
                applyReadingTheme()
                sheet.dismiss()
            }
        )

        container.addView(sectionTitle(getString(R.string.display_tools)))
        val toolsRow = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(4), 0, dp(12)) }
        }
        toolsRow.addView(toggleChip(getString(R.string.crop), cropMargins) {
            cropMargins = !cropMargins
            readerPrefs().edit().putBoolean("crop_margins", cropMargins).apply()
            bitmapCache.clear()
            renderGen.incrementAndGet()
            applyReadingModeUi()
            sheet.dismiss()
        })
        toolsRow.addView(toggleChip(getString(R.string.rotate), rotationDeg != 0) {
            rotationDeg = (rotationDeg + 90) % 360
            bitmapCache.clear()
            renderGen.incrementAndGet()
            applyReadingModeUi()
            sheet.dismiss()
        })
        toolsRow.addView(toggleChip(getString(R.string.stay_awake), keepScreenOn) {
            keepScreenOn = !keepScreenOn
            readerPrefs().edit().putBoolean("keep_screen_on", keepScreenOn).apply()
            applyKeepScreenOn()
            sheet.dismiss()
        })
        container.addView(UiTokens.evenHeight(toolsRow))

        val isPdf = synchronized(docLock) { document?.formatBadge == "PDF" }
        val speaking = ::ttsController.isInitialized && ttsController.isSpeaking
        val tiles = ArrayList<View>()
        fun tile(iconRes: Int, label: Int, active: Boolean = false, onClick: () -> Unit) {
            tiles.add(UiTokens.iconTile(skin, iconRes, getString(label), active) {
                sheet.dismiss()
                onClick()
            })
        }
        tile(R.drawable.ic_zpdf_search, R.string.search) { showSearchSheet() }
        tile(R.drawable.ic_zpdf_toc, R.string.contents) { showTocSheet() }
        tile(R.drawable.ic_zpdf_grid, R.string.pages) { showThumbnailGridSheet() }
        tile(R.drawable.ic_zpdf_star_outline, R.string.bookmarks) { showBookmarksDialog() }
        if (isPdf) {
            tile(R.drawable.ic_zpdf_edit, R.string.mark_and_sign, annotateMode) { setAnnotateMode(!annotateMode) }
            tile(R.drawable.ic_zpdf_form, R.string.fill_form) { showFormFillSheet() }
            tile(R.drawable.ic_zpdf_picture, R.string.save_picture) {
                exportPagePngLauncher.launch("ZPDF_Page_${pageIndex + 1}.png")
            }
        }
        tile(R.drawable.ic_zpdf_text, R.string.page_text) { showPageTextSheet() }
        tile(R.drawable.ic_zpdf_speak, if (speaking) R.string.read_aloud_stop else R.string.read_aloud, speaking) {
            toggleReadAloud()
        }
        tile(R.drawable.ic_zpdf_print, R.string.print) { printCurrentDocument() }
        tile(R.drawable.ic_zpdf_share, R.string.share) { shareCurrentDocument() }
        tile(R.drawable.ic_zpdf_lan, R.string.send_to_computer) { sendCurrentDocToDesktop() }
        for (four in tiles.chunked(4)) {
            val row = LinearLayout(skin).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, 0, 0, dp(8)) }
            }
            for (view in four + List(4 - four.size) { View(skin) }) {
                row.addView(view, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(3), 0, dp(3), 0)
                })
            }
            container.addView(UiTokens.evenHeight(row))
        }

        sheet.setContentView(ScrollView(skin).apply { addView(container) })
        sheet.show()
    }

    private fun buildAnnotateBar(): LinearLayout {
        val bar = LinearLayout(skin).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            background = UiTokens.shapeBg(skin, ui.SURFACE_FLOATING, 18, UiTokens.BRAND_PRIMARY)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            ).apply { setMargins(dp(10), 0, dp(10), dp(12)) }
        }

        val row1 = LinearLayout(skin).apply {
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
            for ((pill, on, fill) in listOf(
                Triple(penBtn, isPen, UiTokens.BRAND_PRIMARY),
                Triple(hiBtn, isHi, UiTokens.FILL_AMBER),
                Triple(textBtn, isText, UiTokens.FILL_BLUE),
                Triple(noteBtn, isNote, UiTokens.FILL_AMBER),
                Triple(redactBtn, isRedact, UiTokens.BRAND_PRIMARY),
                Triple(signBtn, isSig, UiTokens.FILL_GREEN),
            )) {
                pill.background = UiTokens.rippleBg(skin, if (on) fill else ui.SURFACE_ELEVATED, 10)
                pill.setTextColor(if (on) Color.WHITE else UiTokens.color(ui.TEXT_PRIMARY))
                pill.isSelected = on
            }
        }
        inkOverlay.onSignatureStamped = {
            refreshModePills()
            Toast.makeText(this, getString(R.string.signature_placed), Toast.LENGTH_SHORT).show()
        }
        penBtn = makeMiniPill(getString(R.string.pen)) {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            inkOverlay.activeColor = Color.parseColor("#EF4444")
            refreshModePills()
        }
        hiBtn = makeMiniPill(getString(R.string.highlight)) {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = true
            inkOverlay.activeColor = Color.parseColor("#FACC15")
            refreshModePills()
        }
        textBtn = makeMiniPill(getString(R.string.text)) {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = true
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            inkOverlay.activeColor = Color.parseColor("#111827")
            refreshModePills()
            Toast.makeText(this, getString(R.string.text_hint), Toast.LENGTH_SHORT).show()
        }
        noteBtn = makeMiniPill(getString(R.string.note)) {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = true
            inkOverlay.redactMode = false
            inkOverlay.activeHighlighter = false
            refreshModePills()
            Toast.makeText(this, getString(R.string.note_hint), Toast.LENGTH_SHORT).show()
        }
        redactBtn = makeMiniPill(getString(R.string.redact)) {
            inkOverlay.pendingSignature = null
            inkOverlay.textStampMode = false
            inkOverlay.stickyNoteMode = false
            inkOverlay.redactMode = true
            inkOverlay.activeHighlighter = false
            refreshModePills()
            Toast.makeText(this, getString(R.string.redact_hint), Toast.LENGTH_LONG).show()
        }
        signBtn = makeMiniPill(getString(R.string.sign)) {
            showSignatureLibrarySheet { sig ->
                inkOverlay.textStampMode = false
                inkOverlay.stickyNoteMode = false
                inkOverlay.redactMode = false
                inkOverlay.activeHighlighter = false
                inkOverlay.activeColor = Color.parseColor("#111827")
                inkOverlay.pendingSignature = sig
                refreshModePills()
                Toast.makeText(this, getString(R.string.sign_hint, sig.name), Toast.LENGTH_SHORT).show()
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
            "#EF4444" to getString(R.string.red),
            "#2563EB" to getString(R.string.blue),
            "#111827" to getString(R.string.black),
            "#FACC15" to getString(R.string.yellow),
            "#22C55E" to getString(R.string.green),
        )
        for ((hex, name) in colors) {
            val dot = View(skin).apply {
                background = pillBg(hex, dp(12).toFloat(), strokeColor = ui.BORDER_STRONG)
                contentDescription = getString(R.string.ink_color, name)
                layoutParams = LinearLayout.LayoutParams(dp(22), dp(22)).apply { setMargins(dp(4), 0, dp(4), 0) }
                setOnClickListener {
                    inkOverlay.activeColor = Color.parseColor(hex)
                }
            }
            row1.addView(dot)
        }

        val row2 = LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row2.addView(UiTokens.iconButton(
            skin, R.drawable.ic_zpdf_undo, getString(R.string.undo), sizeDp = 44, iconPaddingDp = 11
        ) { inkOverlay.undoLastStroke() })
        row2.addView(makeMiniPill(getString(R.string.clear_page)) { inkOverlay.clearCurrentPage() })
        row2.addView(TextView(skin).apply {
            text = getString(R.string.save_pdf)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(skin, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(8), dp(6), dp(8), dp(6))
            layoutParams = LinearLayout.LayoutParams(
                0,
                LinearLayout.LayoutParams.WRAP_CONTENT,
                1f
            ).apply { setMargins(dp(4), 0, dp(4), 0) }
            setOnClickListener {
                if (!inkOverlay.hasAnyStrokes()) {
                    Toast.makeText(this@OfflinePdfActivity, getString(R.string.marks_none), Toast.LENGTH_SHORT).show()
                } else {
                    saveMarks()
                }
            }
        })
        row2.addView(makeMiniPill(getString(R.string.done)) {
            setAnnotateMode(false)
            if (inkOverlay.hasAnyStrokes()) {
                Toast.makeText(this, getString(R.string.marks_kept), Toast.LENGTH_LONG).show()
            }
        })

        val row1Scroll = android.widget.HorizontalScrollView(skin).apply {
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

    override fun onLaunchOrganizeSave(ops: List<PageOrganizeOp>) {
        pendingOrganizeOps = ops
        val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
        saveOrganizedLauncher.launch("${base}_organized.pdf")
    }

    override fun onLaunchFormSave(values: Map<String, String>, flatten: Boolean) {
        pendingFormValues = values
        pendingFormFlatten = flatten
        val base = titleView.text.toString().removeSuffix(".pdf").ifBlank { "document" }
        saveFilledFormLauncher.launch("${base}_filled.pdf")
    }

    private fun promptTextStamp(nx: Float, ny: Float) = ReaderSheets.promptTextStamp(this, nx, ny)

    private fun promptStickyNote(nx: Float, ny: Float) = ReaderSheets.promptStickyNote(this, nx, ny)

    private fun showSignatureLibrarySheet(onPick: (SavedSignature) -> Unit) =
        ReaderSheets.showSignatureLibrarySheet(this, onPick)

    private fun showFormFillSheet() = ReaderSheets.showFormFillSheet(this)

    private fun toggleReadAloud() = ttsController.toggleReadAloud()

    private fun stopReadAloud() = ttsController.stopReadAloud()

    private fun sendCurrentDocToDesktop() {
        val uri = currentDocUri ?: return
        val activePc = PairedComputersStore.getActive(this)
        val url = activePc?.url?.trim()
        if (url.isNullOrBlank()) {
            Toast.makeText(this, getString(R.string.connect_first), Toast.LENGTH_LONG).show()
            return
        }
        val targetLabel = activePc.name.ifBlank { "ZPDF Desktop" }
        Toast.makeText(this, getString(R.string.sending), Toast.LENGTH_SHORT).show()
        renderExecutor.execute {
            try {
                val sentName = CompanionSync.sendFileToDesktop(this, url, uri)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.sent_to, sentName, targetLabel), Toast.LENGTH_LONG).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.send_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
            Toast.makeText(this, getString(R.string.marks_hint), Toast.LENGTH_SHORT).show()
        } else {
            inkOverlay.visibility = View.GONE
            annotateBar.visibility = View.GONE
            bottomDock.visibility = if (barsVisible) View.VISIBLE else View.GONE
            applyReadingModeUi()
        }
    }

    private fun showSearchSheet() = ReaderSheets.showSearchSheet(this)

    private fun showTocSheet() = ReaderSheets.showTocSheet(this)

    private fun showPageTextSheet() = ReaderSheets.showPageTextSheet(this)

    private fun showThumbnailGridSheet() = ReaderSheets.showThumbnailGridSheet(this)

    private fun printCurrentDocument() {
        val doc = synchronized(docLock) { document } ?: return
        val printManager = getSystemService(Context.PRINT_SERVICE) as? PrintManager
        if (printManager == null) {
            Toast.makeText(this, getString(R.string.print_none), Toast.LENGTH_SHORT).show()
            return
        }
        val safeTitle = doc.title.ifBlank { "ZPDF Document" }
        val adapter = PdfPrintDocumentAdapter(this, doc, docLock, safeTitle)
        val defaultAttrs = PrintAttributes.Builder()
            .setResolution(PrintAttributes.Resolution("zpdf-high", getString(R.string.print_quality), 300, 300))
            .build()
        printManager.print("ZPDF: $safeTitle", adapter, defaultAttrs)
    }

    private fun shareCurrentDocument() {
        val uri = currentDocUri ?: return
        try {
            val send = Intent(Intent.ACTION_SEND).apply {
                type = contentResolver.getType(uri) ?: "application/pdf"
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(send, getString(R.string.share)))
        } catch (e: Exception) {
            Toast.makeText(this, getString(R.string.share_failed, e.said(this)), Toast.LENGTH_SHORT).show()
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
            UiTokens.color(if (marked) ui.ACCENT_AMBER else ui.TEXT_PRIMARY)
        )
        starBtn.contentDescription = if (marked) getString(R.string.bookmark_remove, pageIndex + 1) else getString(R.string.bookmark_add, pageIndex + 1)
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
            if (added) getString(R.string.bookmark_added, pageIndex + 1) else getString(R.string.bookmark_removed),
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun showBookmarksDialog() {
        val pages = getBookmarks().mapNotNull { it.toIntOrNull() }.sorted()
        if (pages.isEmpty()) {
            Toast.makeText(this, getString(R.string.bookmarks_none), Toast.LENGTH_SHORT).show()
            return
        }
        val labels = pages.map { getString(R.string.page_n, it + 1) }.toTypedArray()
        MaterialAlertDialogBuilder(skin)
            .setTitle(getString(R.string.bookmarks_title, pages.size))
            .setItems(labels) { _, which -> goToPage(pages[which]) }
            .setNegativeButton(getString(R.string.close), null)
            .show()
    }

    private fun promptJumpPage() {
        if (pageCount <= 1) return
        val input = EditText(skin).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText((pageIndex + 1).toString())
        }
        MaterialAlertDialogBuilder(skin)
            .setTitle(getString(R.string.go_to_title, pageCount))
            .setView(UiTokens.inQuestion(input))
            .setPositiveButton(getString(R.string.go)) { _, _ ->
                val p = input.text.toString().trim().toIntOrNull()
                if (p != null && p in 1..pageCount) goToPage(p - 1)
            }
            .setNegativeButton(getString(R.string.cancel), null)
            .show()
    }

    // --- UI helper builders ---
    private fun sectionTitle(label: String): TextView = TextView(skin).apply {
        text = label
        setTextColor(UiTokens.color(ui.TEXT_MUTED))
        textSize = 12f
        setTypeface(null, Typeface.BOLD)
        setPadding(0, dp(6), 0, dp(8))
    }

    private fun optionRow(
        items: List<Pair<String, Int>>,
        selected: Int,
        onPick: (Int) -> Unit
    ): LinearLayout {
        return LinearLayout(skin).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
            for ((label, value) in items) {
                addView(toggleChip(label, value == selected) { onPick(value) })
            }
            UiTokens.evenHeight(this)
        }
    }

    private fun toggleChip(label: String, active: Boolean, onClick: () -> Unit): TextView {
        return TextView(skin).apply {
            text = label
            textSize = 13f
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            setTypeface(null, Typeface.BOLD)
            setTextColor(if (active) Color.WHITE else UiTokens.color(ui.TEXT_SECONDARY))
            background = UiTokens.rippleBg(
                skin,
                if (active) UiTokens.BRAND_PRIMARY else ui.SURFACE_ELEVATED,
                10,
                strokeHex = if (active) null else ui.BORDER_SUBTLE
            )
            setPadding(dp(8), dp(10), dp(8), dp(10))
            isSelected = active
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(4), 0, dp(4), 0)
            }
            setOnClickListener { onClick() }
        }
    }

    override fun makeMiniPill(label: String, onClick: () -> Unit): TextView = TextView(skin).apply {
        text = label
        textSize = 13f
        setTypeface(null, Typeface.BOLD)
        gravity = Gravity.CENTER
        minimumHeight = dp(44)
        setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
        background = UiTokens.rippleBg(skin, ui.SURFACE_ELEVATED, 10, ui.BORDER_SUBTLE)
        setPadding(dp(12), dp(8), dp(12), dp(8))
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { setMargins(dp(4), 0, dp(4), 0) }
        setOnClickListener { onClick() }
    }

    override fun pillBg(fillHex: String, radiusPx: Float, strokeColor: String?): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = radiusPx
            setColor(Color.parseColor(fillHex))
            if (strokeColor != null) setStroke(dp(1), Color.parseColor(strokeColor))
        }
    }

    private fun themeName(mode: Int): String = when (mode) {
        THEME_SEPIA -> getString(R.string.sepia)
        THEME_NIGHT -> getString(R.string.night)
        THEME_AMOLED -> getString(R.string.black)
        else -> getString(R.string.light)
    }

    override fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onPause() {
        super.onPause()
        flushProgressUpdate()
    }

    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level >= TRIM_MEMORY_MODERATE) {
            bitmapCache.clear()
            synchronized(docLock) { document?.trimMemory() }
        } else if (level >= TRIM_MEMORY_RUNNING_MODERATE) {
            bitmapCache.trimToHalf()
        }
    }

    override fun onLowMemory() {
        super.onLowMemory()
        bitmapCache.clear()
        synchronized(docLock) { document?.trimMemory() }
    }

    override fun onDestroy() {
        super.onDestroy()
        flushProgressUpdate()
        mainHandler.removeCallbacksAndMessages(null)
        ttsController.shutdown()
        renderGen.incrementAndGet()
        renderExecutor.execute {
            synchronized(docLock) {
                try { document?.close() } catch (_: Exception) {}
                document = null
            }
            bitmapCache.clear()
        }
        renderExecutor.shutdown()
        progressExecutor.shutdown()
    }

    companion object {
        const val EXTRA_PDF_URI = "zpdf_offline_pdf_uri"
        private const val STATE_URI = "uri"
        private const val STATE_MARKS = "marks"
        private const val STATE_ANNOTATING = "annotating"
        private const val STATE_ORGANIZE = "organize"
        private const val STATE_FORM = "form"
        private const val STATE_FLATTEN = "flatten"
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
